#![no_std]
#![no_main]

use core::panic::PanicInfo;
use jnox_native::tmpfs::{unlink, File, SeekFrom};

const FILE: &[u8] = b"/tmp/rust-sdk";
const SHARED: &[u8] = b"/tmp/rust-shared";

fn check(condition: bool, code: i32) -> Result<(), i32> {
    if condition { Ok(()) } else { Err(code) }
}

fn writer() -> Result<(), i32> {
    let mut file = File::create_new(FILE)?;
    check(matches!(File::create_new(FILE), Err(-17)), 101)?;
    let data = [b'R'; 70];
    check(file.write(&data)? == 64 && file.write(&data[64..])? == 6, 102)?;
    check(file.seek(SeekFrom::End(-2))? == 68, 103)?;
    check(file.write(b"OK")? == 2, 104)?;
    let mut again = File::open_read_write(FILE)?;
    check(again.seek(SeekFrom::Current(0))? == 0, 105)?;
    check(again.seek(SeekFrom::Start(68))? == 68, 106)?;
    let mut buf = [0; 3];
    check(again.read(&mut buf)? == 2 && &buf[..2] == b"OK", 107)?;
    check(again.read(&mut buf)? == 0, 108)?;
    check(again.seek(SeekFrom::Current(-71)) == Err(-22), 109)?;
    check(again.seek(SeekFrom::Start(u64::MAX)) == Err(-75), 110)?;
    unlink(FILE)?;
    check(matches!(File::open(FILE), Err(-2)), 111)?;
    check(file.seek(SeekFrom::Start(68))? == 68 && file.read(&mut buf)? == 2 &&
          &buf[..2] == b"OK", 112)?;
    again.close()?;
    check(again.read(&mut buf) == Err(-9), 113)?;
    drop(file);

    let mut shared = File::create_new(SHARED)?;
    check(shared.write(b"shared")? == 6, 114)?;
    drop(shared);
    // A per-client table has eight entries. Sequential drops must release each one.
    for _ in 0..12 {
        drop(File::open(SHARED)?);
    }
    Ok(())
}

fn reader() -> Result<(), i32> {
    let mut file = File::open(SHARED)?;
    let mut buf = [0; 6];
    check(file.read(&mut buf)? == buf.len() && &buf == b"shared", 115)?;
    check(file.write(b"x") == Err(-9), 116)?;
    check(matches!(File::open_read_write(SHARED), Err(-13)), 117)?;
    check(matches!(File::create_new(FILE), Err(-13)), 118)?;
    check(unlink(SHARED) == Err(-13), 119)
}

fn denied() -> Result<(), i32> {
    check(matches!(File::open(SHARED), Err(-13)), 120)?;
    check(matches!(File::create_new(FILE), Err(-13)), 121)
}

const IMAGE: &[u8] = b"/sample.bin";
const COPY: &[u8] = b"/tmp/sample.bin";

fn image_reader() -> Result<(), i32> {
    extern "C" { fn write(fd: i32, data: *const u8, len: usize) -> isize; }
    let mut image = File::open(IMAGE)?;
    let mut copy = File::open(COPY)?;
    check(matches!(File::open_read_write(IMAGE), Err(-13)) && unlink(COPY) == Err(-13), 180)?;
    let digits = b"0123456789abcdef";
    let prefix = b"JNOX FS BYTES ";
    let mut row = [0u8; 90];
    row[..prefix.len()].copy_from_slice(prefix);
    let mut from_image = [0; 37];
    let mut from_ram = [0; 37];
    loop {
        let n = copy.read(&mut from_ram)?;
        check(image.read(&mut from_image)? == n && from_image[..n] == from_ram[..n], 181)?;
        if n == 0 { break; }
        let mut pos = prefix.len();
        for &byte in &from_ram[..n] {
            row[pos] = digits[(byte >> 4) as usize];
            row[pos + 1] = digits[(byte & 15) as usize];
            pos += 2;
        }
        row[pos] = b'\n';
        let length = pos + 1;
        check(unsafe { write(1, row.as_ptr(), length) } == length as isize, 182)?;
    }
    image.close()?;
    copy.close()
}

#[no_mangle]
pub unsafe extern "C" fn main(argc: i32, argv: *const *const u8) -> i32 {
    if argc != 2 || argv.is_null() { return 122; }
    let role = unsafe { *argv.add(1) };
    if role.is_null() { return 122; }
    let mut length = 0;
    while length < 7 && unsafe { *role.add(length) } != 0 { length += 1; }
    let name = unsafe { core::slice::from_raw_parts(role, length) };
    let outcome = match name {
        b"writer" => writer(),
        b"reader" => reader(),
        b"denied" => denied(),
        b"romread" => image_reader(),
        b"romdeny" => check(matches!(File::open(IMAGE), Err(-13)) &&
                            matches!(File::open(COPY), Err(-13)), 183),
        _ => return 122,
    };
    match outcome {
        Ok(()) => 90,
        Err(status) => status,
    }
}

#[panic_handler]
fn panic(_: &PanicInfo<'_>) -> ! {
    jnox_native::exit(123)
}
