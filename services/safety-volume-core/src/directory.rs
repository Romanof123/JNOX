use super::{crc32c, Record, Sector, EBADMSG, ENOENT, ENOSPC, SECTOR_BYTES};

pub(super) const MAGIC: &[u8; 8] = b"JNXSAFE2";
const FILE_MAGIC: &[u8; 8] = b"JNXFILE2";
const SLOTS: usize = 4;
const NAME_BYTES: usize = 31;

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) struct Directory {
    count: u8,
    names: [[u8; NAME_BYTES + 1]; SLOTS],
}

impl Directory {
    pub(super) fn decode(sector: &Sector, capacity: u64) -> Result<Self, i64> {
        let count = sector[8];
        if &sector[..8] != MAGIC || !(2..=4).contains(&count)
            || sector[9..16].iter().any(|&b| b != 0)
            || sector[16 + usize::from(count) * 32..508].iter().any(|&b| b != 0)
            || crc32c(&sector[..508]).to_le_bytes() != sector[508..]
        {
            return Err(EBADMSG);
        }
        if capacity < 1 + u64::from(count) * 4 { return Err(ENOSPC); }
        let mut directory = Self { count, names: [[0; NAME_BYTES + 1]; SLOTS] };
        for (i, entry) in sector[16..16 + usize::from(count) * 32].chunks_exact(32).enumerate() {
            let len = usize::from(entry[0]);
            if !(1..=NAME_BYTES).contains(&len) { return Err(EBADMSG); }
            let name = &entry[1..=len];
            if !name.iter().all(|&b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
                || entry[len + 1..].iter().any(|&b| b != 0)
                || directory.names[..i].iter().any(|existing| existing.as_slice() == entry)
            {
                return Err(EBADMSG);
            }
            directory.names[i].copy_from_slice(entry);
        }
        Ok(directory)
    }

    pub(super) fn lookup(&self, path: &[u8]) -> Result<FileSlot<'_>, i64> {
        let name = path.strip_prefix(b"/safe/").ok_or(ENOENT)?;
        self.names[..usize::from(self.count)].iter().enumerate().find_map(|(index, entry)| {
            let stored = &entry[1..=usize::from(entry[0])];
            (stored == name).then_some(FileSlot { index: index as u8, name: stored })
        }).ok_or(ENOENT)
    }
}

#[derive(Clone, Copy)]
pub(super) struct FileSlot<'a> {
    index: u8,
    name: &'a [u8],
}

impl FileSlot<'_> {
    pub(super) fn base(self) -> u64 { 1 + 4 * u64::from(self.index) }

    pub(super) fn decode(self, sector: &Sector) -> Option<Record> {
        let generation = u64::from_le_bytes(sector[8..16].try_into().unwrap());
        let length = u32::from_le_bytes(sector[16..20].try_into().unwrap()) as usize;
        let data_crc = u32::from_le_bytes(sector[24..28].try_into().unwrap());
        let record = Record { generation, length, data_crc };
        let end = 28 + self.name.len();
        if &sector[..8] != FILE_MAGIC || generation == 0 || length > SECTOR_BYTES
            || sector[20] != record.bank() || sector[21] != self.index
            || usize::from(sector[22]) != self.name.len() || sector[23] != 0
            || &sector[28..end] != self.name || sector[end..508].iter().any(|&b| b != 0)
            || crc32c(&sector[..508]).to_le_bytes() != sector[508..]
        {
            return None;
        }
        Some(record)
    }

    pub(super) fn encode(self, record: &Record, sector: &mut Sector) {
        record.fields(FILE_MAGIC, sector);
        sector[21] = self.index;
        sector[22] = self.name.len() as u8;
        sector[28..28 + self.name.len()].copy_from_slice(self.name);
        Record::seal(sector);
    }
}

pub(super) fn select(a: Option<Record>, b: Option<Record>) -> Result<(Record, bool), i64> {
    match (a, b) {
        (Some(a), Some(b)) if a == b => Ok((a, true)),
        (Some(a), Some(b)) if b.generation.checked_add(1) == Some(a.generation) => Ok((a, false)),
        (Some(valid), None) | (None, Some(valid)) => Ok((valid, false)),
        _ => Err(EBADMSG),
    }
}
