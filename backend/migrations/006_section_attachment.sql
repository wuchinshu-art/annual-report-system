-- 附件與圖片：節與上傳檔案的關聯（檔案本身在 attachment，以 SHA-256 為鍵）
create table section_attachment(
  id integer primary key,
  section_id integer not null references section on delete cascade,
  sha256 text not null references attachment,
  kind text not null check(kind in ('image','file')),   -- image＝內文圖片；file＝參考附件（不匯出）
  file_name text not null,
  created_by text not null,
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  removed_by text, removed_at text
) strict;
create index section_attachment_section on section_attachment(section_id, kind);
