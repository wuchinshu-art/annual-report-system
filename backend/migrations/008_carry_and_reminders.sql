-- 沿用去年內容：版本標記加上 carry（建立報告時帶入去年定版內容）。SQLite 不能改 check，只能重建表；
-- 舊表的觸發器在 drop table 時一併刪除、不會觸發，新表建好後重建相同的觸發器。
create table section_version_new(
  id integer primary key, section_id integer not null references section on delete cascade,
  ver integer not null,
  content text not null check(json_valid(content)),
  hash text not null,
  file_sha256 text references attachment,
  milestone text check(milestone in ('auto','manual','submit','return','approve','restore','template','carry')),
  created_by text not null,
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  restored_from integer,
  unique(section_id, ver)
) strict;
insert into section_version_new(id, section_id, ver, content, hash, file_sha256, milestone, created_by, created_at, restored_from)
  select id, section_id, ver, content, hash, file_sha256, milestone, created_by, created_at, restored_from from section_version;
drop table section_version;
alter table section_version_new rename to section_version;
create trigger sv_no_upd before update on section_version begin select raise(abort,'append-only'); end;
create trigger sv_no_del before delete on section_version
  when exists(select 1 from section where id=old.section_id)
begin select raise(abort,'append-only'); end;

-- 截止日提醒：每人每天最多一封彙整信
create table reminder_sent(
  account text not null,
  day text not null,
  sections integer not null,
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  primary key(account, day)
) strict;
