use jnox_media_fs::{Disk, Format, Media};
use std::{env, fs::File, io::{Read, Seek, SeekFrom}};

struct ReadOnlyFile(File);

impl Disk for ReadOnlyFile {
    fn sectors(&self) -> u64 { self.0.metadata().unwrap().len() / 512 }
    fn read(&mut self, lba: u64, dest: &mut [u8; 512]) -> Result<(), i64> {
        self.0.seek(SeekFrom::Start(lba * 512)).map_err(|_| -5i64)?;
        self.0.read_exact(dest).map_err(|_| -5i64)
    }
}

fn main() {
    let args: Vec<_> = env::args().collect();
    let (fs, volume, source) = (&args[1], &args[2], std::fs::read(&args[3]).unwrap());
    let disk = ReadOnlyFile(File::open(volume).unwrap());
    let mut media = Media::mount(disk, Format::from_name(fs.as_bytes()).unwrap()).unwrap();
    let path = b"/media/DOCS/HELLO.BIN";
    let size = source.len() as u64;
    let mut count = 0;
    for at in [0, 1, 510, 511, 512, 513, 4094, 4095, 4096, 4097, size - 1, size, size + 1, u64::MAX] {
        for width in [1, 2, 7, 511, 512] {
            let mut out = [0xa5; 512];
            let n = size.saturating_sub(at).min(width as u64) as usize;
            assert_eq!(media.read_at(path, at, &mut out[..width]), Ok((size, n)));
            let start = at.min(size) as usize;
            assert_eq!(&out[..n], &source[start..start + n]);
            assert!(out[n..].iter().all(|&c| c == 0xa5));
            count += 1;
        }
    }
    println!("{fs} independent reader spans {count}");
    for width in [0, 513] {
        let mut out = [0xa5; 513];
        assert_eq!(media.read_at(path, 0, &mut out[..width]), Err(-22));
        assert_eq!(out, [0xa5; 513]);
    }
    let mut out = [0xa5; 1];
    for (name, errno) in [(&b"/media/DOCS"[..], -21), (b"/media/ROOT.BIN/NEST", -20),
        (b"/media/DOCS/./HELLO.BIN", -22), (b"/media/DOCS//HELLO.BIN", -22),
        (b"/media/DOCS/../ROOT.BIN", -22), (b"/media/na\xc3\xafve", -22),
        (b"/media/A/B/C/D/E", -36)] {
        assert_eq!(media.read_at(name, 0, &mut out), Err(errno));
        assert_eq!(out, [0xa5]);
    }
    for length in [63, 64] {
        let name = [b"/media/".as_slice(), &vec![b'A'; length - 7]].concat();
        let expected = if length == 64 { -36 } else if fs == "fat32" { -95 } else { -2 };
        assert_eq!(media.read_at(&name, 0, &mut out), Err(expected));
        assert_eq!(out, [0xa5]);
    }
    let lower = media.read_at(b"/media/docs/hello.bin", 0, &mut out);
    if fs == "ext4" { assert_eq!(lower, Err(-2)); assert_eq!(out, [0xa5]); }
    else { assert_eq!(lower, Ok((size, 1))); assert_eq!(out[0], source[0]); }
    println!("{fs} 12 name and width checks passed");
}
