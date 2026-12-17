-- 報告類型改由 admin 維護：新增 report_type 表，template 與 report 改參照它（拿掉寫死的 check）。
-- SQLite 不能改 check 條件，只能重建表；db.migrate() 在 foreign_keys=off 下執行並在 commit 前做 foreign_key_check。
create table report_type(
  code text primary key check(length(code) between 2 and 30 and code glob '[a-z]*' and code not glob '*[^a-z0-9_]*'),
  name text not null unique check(length(trim(name)) > 0),
  description text,
  active integer not null default 1,
  seq integer not null default 0,
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
) strict;
insert into report_type(code, name, description, seq) values
  ('agm', '股東會年報', '依「公開發行公司年報應行記載事項準則」編製', 1),
  ('esg', '永續報告書', '依 GRI、SASB、TCFD／IFRS S2 與永續報告書作業辦法編製', 2),
  ('internal', '內部年度報告', '公司對內的年度經營報告', 3);

create table template_new(
  id integer primary key,
  report_type text not null references report_type,
  name text not null,
  structure text not null check(json_valid(structure)),
  docx_path text not null,
  active integer not null default 1,
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
) strict;
insert into template_new(id, report_type, name, structure, docx_path, active, created_at)
  select id, report_type, name, structure, docx_path, active, created_at from template;
drop table template;
alter table template_new rename to template;

create table report_new(
  id integer primary key,
  report_type text not null references report_type,
  year integer not null, title text not null,
  template_id integer not null references template,
  owner text not null references app_user,
  status text not null default 'drafting' check(status in ('drafting','approving','frozen','revising')),
  due_date text, prev_report_id integer references report,
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  unique(report_type, year)
) strict;
insert into report_new(id, report_type, year, title, template_id, owner, status, due_date, prev_report_id, created_at)
  select id, report_type, year, title, template_id, owner, status, due_date, prev_report_id, created_at from report;
drop table report;
alter table report_new rename to report;
