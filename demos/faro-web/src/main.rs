use anyhow::{anyhow, bail, ensure, Context, Result};
use serde::{Deserialize, Serialize};
use std::{
    env,
    io::{self, Read, Write},
    net::{IpAddr, SocketAddr, TcpStream, ToSocketAddrs},
    time::Duration,
};
use suppaftp::{
    list::{File as FtpFile, PosixPexQuery},
    types::FileType,
    FtpError, RustlsConnector, RustlsFtpStream as FtpStream,
};
mod sftp;

// Hosted sessions pin the validated address while TLS still verifies the hostname.
fn dial_addresses(host: &str, port: u16) -> Result<Vec<SocketAddr>> {
    if let Some(pin) = env::var_os("FARO_WEB_DIAL_IP") {
        let ip: IpAddr = pin.to_str().context("Invalid destination")?.parse()?;
        return Ok(vec![SocketAddr::new(ip, port)]);
    }
    Ok((host, port).to_socket_addrs()?.collect())
}

struct Stamp {
    modified: i64,
}
struct Options {
    overwrite: Overwrite,
}
include!(concat!(env!("OUT_DIR"), "/from_faro.rs"));

const LIMIT: u64 = 16 * 1024 * 1024;

fn listing(ftp: &mut FtpStream, path: &str) -> Result<DirectoryListing> {
    if let Ok(lines) = ftp.mlsd(Some(path)) {
        return parse_entries(path, &lines, true);
    }
    let lines = ftp
        .list(Some(&format!("-a {path}")))
        .or_else(|_| ftp.list(Some(path)))?;
    parse_entries(path, &lines, false)
}

fn parent(path: &str) -> &str {
    match path.rsplit_once('/') {
        Some(("", _)) | None => "/",
        Some((dir, _)) => dir,
    }
}

fn lookup(ftp: &mut FtpStream, path: &str) -> Result<Option<DirEntry>> {
    let list = listing(ftp, parent(path))?;
    ensure!(list.skipped_entries == 0, "Directory listing is incomplete");
    Ok(list.entries.into_iter().find(|e| e.path == path))
}

fn policy(id: &str) -> Result<Overwrite> {
    match id {
        "0" => Ok(Overwrite::Skip),
        "1" => Ok(Overwrite::Newer),
        "2" => Ok(Overwrite::Always),
        _ => bail!("Unknown transfer policy"),
    }
}

fn upload(ftp: &mut FtpStream, path: &str, args: &[String]) -> Result<()> {
    let existing = lookup(ftp, path)?;
    ensure!(
        existing.as_ref().is_none_or(|e| e.kind == FileKind::File),
        "Destination is not a regular file"
    );
    let overwrite = policy(&args[0])?;
    let action = native_action(
        Stamp {
            modified: args[1].parse()?,
        },
        existing.as_ref().map(|e| Stamp {
            modified: e.modified.unwrap_or(0),
        }),
        Options { overwrite },
    );
    if action == ItemAction::Skip {
        print!("{}", serde_json::json!({"action":"skip"}));
        return Ok(());
    }
    let mut buf = Vec::new();
    io::stdin().take(LIMIT + 1).read_to_end(&mut buf)?;
    ensure!(buf.len() as u64 <= LIMIT, "Maximum file size is 16 MiB");
    // The web host serializes its requests. Stage bytes before publishing the name.
    let token = &args[2];
    ensure!(
        token.len() == 32 && token.bytes().all(|b| b.is_ascii_hexdigit()),
        "Invalid staging name"
    );
    let tmp = join(parent(path), &format!(".faro-{token}.upload"));
    let old = join(parent(path), &format!(".faro-{token}.previous"));
    let result = (|| -> Result<()> {
        let bytes = ftp.put_file(&tmp, &mut io::Cursor::new(&buf))?;
        ensure!(
            bytes == buf.len() as u64 && ftp.size(&tmp)? as u64 == bytes,
            "Upload size mismatch"
        );
        if existing.is_some() {
            ftp.rename(path, &old)?;
        }
        if let Err(error) = ftp.rename(tmp.as_str(), path) {
            if existing.is_some() {
                ftp.rename(old.as_str(), path)
                    .context("Failed restoring previous file")?;
            }
            return Err(error.into());
        }
        if existing.is_some() {
            ftp.rm(&old)?;
        }
        Ok(())
    })();
    if result.is_err() {
        let _ = ftp.rm(&tmp);
    }
    result?;
    print!(
        "{}",
        serde_json::json!({"action":action, "bytes":buf.len()})
    );
    Ok(())
}

fn checked(path: &str) -> Result<&str> {
    ensure!(
        path.starts_with('/')
            && !path.contains('\\')
            && !path.chars().any(char::is_control)
            && (path == "/"
                || path[1..]
                    .split('/')
                    .all(|s| !s.is_empty() && s != "." && s != "..")),
        "Invalid remote path"
    );
    Ok(path)
}

fn run() -> Result<()> {
    let args: Vec<String> = env::args().skip(1).collect();
    let op = args.first().context("Missing operation")?.as_str();
    if op == "oracle" {
        let cases: Vec<(bool, String, i64, i64)> = serde_json::from_reader(io::stdin())?;
        let mut out = Vec::new();
        for (exists, id, src, dest) in cases {
            out.push(native_action(
                Stamp { modified: src },
                exists.then_some(Stamp { modified: dest }),
                Options {
                    overwrite: policy(&id)?,
                },
            ));
        }
        serde_json::to_writer(io::stdout(), &out)?;
        return Ok(());
    }
    let input_path = args.get(1).context("Missing path")?;
    let path = if op == "connect" {
        ensure!(
            !input_path.chars().any(char::is_control),
            "Invalid starting folder"
        );
        input_path
    } else {
        checked(input_path)?
    };
    ensure!(
        path != "/" || matches!(op, "list" | "connect"),
        "Select a file or folder"
    );
    if env::var("FARO_WEB_FTP_MODE")? == "sftp" {
        return tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()?
            .block_on(sftp::run(op, path, &args[2..]));
    }
    let host = env::var("FARO_WEB_FTP_HOST")?;
    let port: u16 = env::var("FARO_WEB_FTP_PORT")?.parse()?;
    let timeout = Duration::from_secs(12);
    let control = dial_addresses(&host, port)?
        .into_iter()
        .find_map(|addr| FtpStream::connect_timeout(addr, timeout).ok())
        .context("Could not connect to the configured FTP server")?;
    let peer = control.get_ref().peer_addr()?.ip();
    let mut ftp = control.passive_stream_builder(move |data| {
        if env::var_os("FARO_WEB_DIAL_IP").is_some() && data.port() < 1024 {
            return Err(FtpError::ConnectionError(io::Error::new(io::ErrorKind::InvalidInput, "Expected a passive data port above 1023")));
        }
        let socket = TcpStream::connect_timeout(&SocketAddr::new(peer, data.port()), timeout)
            .map_err(FtpError::ConnectionError)?;
        socket
            .set_read_timeout(Some(timeout))
            .map_err(FtpError::ConnectionError)?;
        socket
            .set_write_timeout(Some(timeout))
            .map_err(FtpError::ConnectionError)?;
        Ok(socket)
    });
    ftp.get_ref().set_read_timeout(Some(timeout))?;
    ftp.get_ref().set_write_timeout(Some(timeout))?;
    if env::var("FARO_WEB_FTP_MODE")? == "ftps" {
        let mut roots = rustls::RootCertStore::empty();
        roots.add_parsable_certificates(rustls_native_certs::load_native_certs().certs);
        if let Some(ca) = env::var_os("FARO_WEB_FTP_CA_PEM") {
            let mut file = io::BufReader::new(std::fs::File::open(ca)?);
            for cert in rustls_pemfile::certs(&mut file) {
                roots.add(cert?)?;
            }
        }
        let tls = rustls::ClientConfig::builder()
            .with_root_certificates(roots)
            .with_no_client_auth();
        ftp = ftp.into_secure(RustlsConnector::from(std::sync::Arc::new(tls)), &host)?;
    }
    ftp.login(
        &env::var("FARO_WEB_FTP_USER")?,
        &env::var("FARO_WEB_FTP_PASS")?,
    )?;
    ftp.transfer_type(FileType::Binary)?;
    match op {
        "connect" => {
            if path != "." {
                ftp.cwd(path)?;
            }
            let home = ftp.pwd()?;
            checked(&home)?;
            listing(&mut ftp, &home)?;
            serde_json::to_writer(io::stdout(), &serde_json::json!({"path":home}))?;
        }
        "list" => serde_json::to_writer(io::stdout(), &listing(&mut ftp, path)?)?,
        "download" => {
            let file = lookup(&mut ftp, path)?.context("File missing")?;
            ensure!(
                file.kind == FileKind::File && file.size <= LIMIT,
                "Choose a regular file up to 16 MiB"
            );
            let mut stream = ftp.retr_as_stream(path)?;
            let mut data = Vec::new();
            (&mut stream).take(LIMIT + 1).read_to_end(&mut data)?;
            ensure!(
                data.len() as u64 == file.size && data.len() as u64 <= LIMIT,
                "File changed during download"
            );
            ftp.finalize_retr_stream(stream)?;
            io::stdout().write_all(&data)?;
        }
        "upload" if args.len() == 5 => upload(&mut ftp, path, &args[2..])?,
        "mkdir" => ftp.mkdir(path)?,
        "rename" => {
            let to = checked(args.get(2).context("Missing destination")?)?;
            ensure!(
                to != "/" && lookup(&mut ftp, to)?.is_none(),
                "Destination already exists"
            );
            ftp.rename(path, to)?;
        }
        "remove" => {
            let entry = lookup(&mut ftp, path)?.context("Entry missing")?;
            if entry.kind == FileKind::Directory {
                ftp.rmdir(path)?;
            } else {
                ftp.rm(path)?;
            }
        }
        _ => return Err(anyhow!("Unknown operation")),
    }
    let _ = ftp.quit();
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("{error:#}");
        std::process::exit(1);
    }
}
