//! Exercise the unmodified x86 guest ELF loader on the same files linked on Linux.
#[allow(dead_code)]
#[path = "../../../arch/x86_64/native_elf.rs"]
mod native_elf;

fn main() {
    let mut args = std::env::args_os().skip(1);
    let path = args.next().expect("supply one ELF path");
    assert!(args.next().is_none());
    let bytes = std::fs::read(path).expect("read ELF");
    let (mut text, mut data) = ([0u8; 4096], [0u8; 4096]);
    match native_elf::load(&bytes, &mut text, &mut data) {
        Ok(entry) => println!("ACCEPT entry={entry:#x}"),
        Err(error) => {
            println!("REJECT {error:?}");
            std::process::exit(3);
        }
    }
}
