use quote::ToTokens;
use std::{env, fs, path::PathBuf};

// Compile the same listing parsers and timestamp rule the Faro checkout uses.
fn items(file: &str, names: &[&str]) -> String {
    println!("cargo:rerun-if-changed={file}");
    let source = fs::read_to_string(file).expect("expected a sibling Faro checkout");
    let parsed = syn::parse_file(&source).unwrap();
    let mut selected = Vec::new();
    for item in parsed.items {
        let ident = match &item {
            syn::Item::Fn(f) => &f.sig.ident,
            syn::Item::Struct(s) => &s.ident,
            syn::Item::Enum(e) => &e.ident,
            _ => continue,
        };
        if names.contains(&ident.to_string().as_str()) {
            selected.push(item.into_token_stream().to_string());
        }
    }
    assert_eq!(selected.len(), names.len(), "Faro source changed in {file}");
    selected.join("\n")
}

fn main() {
    let base = "../../../Faro/src-tauri/src";
    let types = items(
        &format!("{base}/remotefs/mod.rs"),
        &["FileKind", "DirEntry", "DirectoryListing"],
    );
    let parser = items(
        &format!("{base}/remotefs/ftp.rs"),
        &[
            "join",
            "posix_mode",
            "entry_from_listing",
            "entry_from_mlsd",
            "parse_mlsd_time",
            "parse_entries",
        ],
    );
    let copy = format!("{base}/copyto.rs");
    let mtime = items(&copy, &["as_ms", "ItemAction", "Overwrite"]);
    let src = fs::read_to_string(copy).unwrap();
    let body = src
        .split_once("let action = match dest_tree.files.get(&rel_dest) {")
        .unwrap()
        .1
        .split_once("let renamed =")
        .unwrap()
        .0
        .trim()
        .strip_suffix(';')
        .unwrap();
    let policy = format!("fn native_action(entry: Stamp, existing: Option<Stamp>, opts: Options) -> ItemAction {{ match existing {{ {body} }}");
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("from_faro.rs");
    fs::write(out, [types, parser, mtime, policy].join("\n")).unwrap();
}
