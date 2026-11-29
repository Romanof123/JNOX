#[cfg(feature = "packaged-root")]
#[path = "../../kernel/build_native_rom.rs"]
mod native_rom_format;

#[cfg(feature = "packaged-root")]
use std::{env, fmt::Write, fs, io::Read, path::PathBuf};

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    #[cfg(feature = "packaged-root")]
    embed_rom();
}

#[cfg(feature = "packaged-root")]
fn embed_rom() {
    println!("cargo:rerun-if-changed=../../kernel/build_native_rom.rs");
    println!("cargo:rerun-if-env-changed=JNOX_NAMESPACE_ROM");
    let input = PathBuf::from(env::var_os("JNOX_NAMESPACE_ROM").expect("set JNOX_NAMESPACE_ROM"));
    assert!(input.is_absolute() && input.is_file(), "expected absolute regular ROM image path");
    println!("cargo:rerun-if-changed={}", input.display());
    let mut image = Vec::with_capacity(8193);
    fs::File::open(&input).expect("open namespace image").take(8193)
        .read_to_end(&mut image).expect("read packaged namespace image");
    let records = native_rom_format::entries(&image);
    let mut table = String::from("pub const ENTRIES: &[(&[u8], usize, usize)] = &[\n");
    for (name, offset, length) in records {
        assert!(name != "tmp", "packaged file collides with the /tmp mount");
        writeln!(table, "    (b{name:?}, {offset}, {length}),").unwrap();
    }
    table.push_str("];\n");
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    fs::write(out.join("namespace.rom"), image).expect("snapshot checked ROM bytes");
    fs::write(out.join("namespace.rs"), table).expect("write checked ROM index");
}
