use super::{
    checked, join, native_action, parent, policy, DirEntry, DirectoryListing, FileKind, ItemAction,
    Options, Stamp, LIMIT,
};
use anyhow::{bail, ensure, Context, Result};
use async_trait::async_trait;
use russh::client;
use russh_keys::key::PublicKey;
use russh_sftp::{
    client::{error::Error as SftpError, SftpSession},
    protocol::{FileAttributes, OpenFlags, StatusCode},
};
use serde_json::json;
use std::{
    env,
    io::{self, Read, Write},
    sync::{Arc, Mutex},
};
use tokio::io::{AsyncReadExt, AsyncWriteExt};

struct HostKey {
    expected: String,
    seen: Arc<Mutex<Option<(String, String)>>>,
}

#[async_trait]
impl client::Handler for HostKey {
    type Error = russh::Error;
    async fn check_server_key(&mut self, key: &PublicKey) -> Result<bool, Self::Error> {
        let fingerprint = format!("SHA256:{}", key.fingerprint());
        let ok = fingerprint == self.expected;
        *self.seen.lock().unwrap() = Some((fingerprint, key.name().to_owned()));
        Ok(ok)
    }
}

async fn stat(fs: &SftpSession, path: &str) -> Result<Option<FileAttributes>> {
    match fs.symlink_metadata(path).await {
        Ok(attr) => Ok(Some(attr)),
        Err(SftpError::Status(status)) if status.status_code == StatusCode::NoSuchFile => Ok(None),
        Err(error) => Err(error.into()),
    }
}

async fn listing(fs: &SftpSession, path: &str) -> Result<DirectoryListing> {
    let mut entries = Vec::new();
    let mut skipped_entries = 0;
    for item in fs.read_dir(path).await? {
        let name = item.file_name();
        if matches!(name.as_str(), "." | "..") {
            continue;
        }
        let child = join(path, &name);
        if name.is_empty() || name.contains('/') || checked(&child).is_err() {
            skipped_entries += 1;
            continue;
        }
        let a = item.metadata();
        let kind = if a.is_dir() {
            FileKind::Directory
        } else if a.is_symlink() {
            FileKind::Symlink
        } else if a.is_regular() {
            FileKind::File
        } else {
            FileKind::Other
        };
        let link_dir =
            kind == FileKind::Symlink && fs.metadata(&child).await.is_ok_and(|attr| attr.is_dir());
        entries.push(DirEntry {
            name,
            path: child,
            kind,
            link_dir,
            size: a.size.unwrap_or(0),
            modified: a.mtime.map(i64::from),
            mode: a.permissions,
            etag: None,
        });
    }
    Ok(DirectoryListing {
        entries,
        skipped_entries,
    })
}

async fn upload(fs: &SftpSession, path: &str, args: &[String]) -> Result<()> {
    ensure!(args.len() == 3, "Invalid transfer options");
    let existing = stat(fs, path).await?;
    ensure!(
        existing.as_ref().is_none_or(|a| a.is_regular()),
        "Destination is not a regular file"
    );
    let action = native_action(
        Stamp {
            modified: args[1].parse()?,
        },
        existing.as_ref().map(|a| Stamp {
            modified: a.mtime.unwrap_or(0).into(),
        }),
        Options {
            overwrite: policy(&args[0])?,
        },
    );
    if action == ItemAction::Skip {
        print!("{}", json!({"action":"skip"}));
        return Ok(());
    }
    let id = &args[2];
    ensure!(
        id.len() == 32 && id.bytes().all(|b| b.is_ascii_hexdigit()),
        "Invalid staging name"
    );
    let tmp = join(parent(path), &format!(".faro-{id}.upload"));
    let old = join(parent(path), &format!(".faro-{id}.previous"));
    let mut data = Vec::new();
    io::stdin().take(LIMIT + 1).read_to_end(&mut data)?;
    ensure!(data.len() as u64 <= LIMIT, "Maximum file size is 16 MiB");
    let mut f = fs
        .open_with_flags(
            &*tmp,
            OpenFlags::WRITE | OpenFlags::CREATE | OpenFlags::EXCLUDE,
        )
        .await?;
    let result: Result<()> = async {
        f.write_all(&data).await?;
        f.shutdown().await?;
        ensure!(
            fs.metadata(&*tmp).await?.size == Some(data.len() as u64),
            "Upload size mismatch"
        );
        if existing.is_some() {
            fs.rename(path, &*old).await?;
        }
        if let Err(error) = fs.rename(&*tmp, path).await {
            if existing.is_some() {
                fs.rename(&*old, path)
                    .await
                    .context("Restoring previous file")?;
            }
            return Err(error.into());
        }
        if existing.is_some() {
            fs.remove_file(&*old).await?;
        }
        Ok(())
    }
    .await;
    if result.is_err() {
        let _ = fs.remove_file(&*tmp).await;
    }
    result?;
    print!("{}", json!({"action":action,"bytes":data.len()}));
    Ok(())
}

pub async fn run(op: &str, path: &str, args: &[String]) -> Result<()> {
    let host = env::var("FARO_WEB_FTP_HOST")?;
    let port: u16 = env::var("FARO_WEB_FTP_PORT")?.parse()?;
    let expected = env::var("FARO_WEB_HOST_KEY").unwrap_or_default();
    let seen = Arc::new(Mutex::new(None));
    let verifier = HostKey {
        expected: expected.clone(),
        seen: seen.clone(),
    };
    let addresses = super::dial_addresses(&host, port)?;
    let mut ssh = match client::connect(
        Arc::new(client::Config::default()),
        addresses.as_slice(),
        verifier,
    )
    .await
    {
        Ok(ssh) => ssh,
        Err(error) => {
            if let Some((fingerprint, algorithm)) = seen.lock().unwrap().as_ref() {
                if fingerprint != &expected {
                    if op == "connect" {
                        print!("{}", json!({"hostKey":fingerprint,"algorithm":algorithm}));
                        return Ok(());
                    }
                    bail!("SSH host key changed. Reconnect and verify its fingerprint.");
                }
            }
            return Err(error).context("SSH connection");
        }
    };
    let user = env::var("FARO_WEB_FTP_USER")?;
    let authenticated = if let Ok(pem) = env::var("FARO_WEB_PRIVATE_KEY") {
        let phrase = env::var("FARO_WEB_KEY_PASSPHRASE").ok();
        let key = russh_keys::decode_secret_key(&pem, phrase.as_deref().filter(|s| !s.is_empty()))
            .context("Could not read the selected private key or passphrase")?;
        ssh.authenticate_publickey(&user, Arc::new(key)).await?
    } else {
        ssh.authenticate_password(&user, env::var("FARO_WEB_FTP_PASS")?)
            .await?
    };
    ensure!(authenticated, "SSH authentication was refused");
    let channel = ssh.channel_open_session().await?;
    channel.request_subsystem(true, "sftp").await?;
    let fs = SftpSession::new(channel.into_stream()).await?;
    match op {
        "connect" => {
            let home = fs.canonicalize(path).await?;
            checked(&home)?;
            listing(&fs, &home).await?;
            print!("{}", json!({"path":home}));
        }
        "list" => serde_json::to_writer(io::stdout(), &listing(&fs, path).await?)?,
        "download" => {
            let mut file = fs.open(path).await?;
            let attr = file.metadata().await?;
            ensure!(
                attr.is_regular() && attr.size.is_some_and(|n| n <= LIMIT),
                "Choose a regular file up to 16 MiB"
            );
            let mut data = Vec::new();
            (&mut file).take(LIMIT + 1).read_to_end(&mut data).await?;
            ensure!(
                Some(data.len() as u64) == attr.size,
                "File changed during download"
            );
            io::stdout().write_all(&data)?;
        }
        "upload" => upload(&fs, path, args).await?,
        "mkdir" => fs.create_dir(path).await?,
        "rename" => {
            let to = checked(args.first().context("Missing destination")?)?;
            ensure!(
                to != "/" && stat(&fs, to).await?.is_none(),
                "Destination already exists"
            );
            fs.rename(path, to).await?;
        }
        "remove" => {
            if fs.symlink_metadata(path).await?.is_dir() {
                fs.remove_dir(path).await?;
            } else {
                fs.remove_file(path).await?;
            }
        }
        _ => bail!("Unknown operation"),
    }
    let _ = fs.close().await;
    Ok(())
}
