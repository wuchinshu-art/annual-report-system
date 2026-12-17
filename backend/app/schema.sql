-- migration 1：完整 DDL（依開發計畫；角色 admin / pm）
create table app_user(
  account text primary key,                    -- sAMAccountName，一律小寫
  name text not null, email text, dept_code text, manager text,
  roles text not null default '[]' check(json_valid(roles)),  -- ["admin","pm"]
  manual_override integer not null default 0,  -- 1 = 部門/主管由 admin 維護，不被 AD 覆蓋
  active integer not null default 1, synced_at text
) strict;

create table session(
  token_hash text primary key, account text not null references app_user, expires_at text not null
) strict;

create table proxy(
  id integer primary key,
  account text not null references app_user, proxy_account text not null references app_user,
  start_at text not null, end_at text not null, check(start_at < end_at)
) strict;

create table template(
  id integer primary key,
  report_type text not null check(report_type in ('agm','esg','internal')),
  name text not null,
  structure text not null check(json_valid(structure)),  -- [{title,guide,sections:[{code,title,dept,guide,kind,content}]}]
  docx_path text not null,
  active integer not null default 1,
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
) strict;

create table report(
  id integer primary key,
  report_type text not null check(report_type in ('agm','esg','internal')),
  year integer not null, title text not null,
  template_id integer not null references template,
  owner text not null references app_user,          -- 專案經理（報告窗口）
  status text not null default 'drafting' check(status in ('drafting','approving','frozen','revising')),
  due_date text, prev_report_id integer references report,
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  unique(report_type, year)
) strict;

create table chapter(
  id integer primary key, report_id integer not null references report on delete cascade,
  seq integer not null, title text not null, guide text
) strict;

create table section(
  id integer primary key, chapter_id integer not null references chapter on delete cascade,
  seq integer not null, code text, title text not null, guide text,
  kind text not null default 'rich' check(kind in ('rich','upload')),
  dept_code text, writer text references app_user, reviewer text references app_user,
  due_date text,
  status text not null default 'draft' check(status in ('draft','submitted','approved','frozen')),
  current_ver integer not null default 0, approved_ver integer,
  prev_section_id integer references section,
  lock_by text, lock_at text
) strict;
create index section_chapter on section(chapter_id, seq);

create table attachment(
  sha256 text primary key, file_name text not null, mime text not null,
  size integer not null, created_by text not null, created_at text not null
) strict;

create table section_version(
  id integer primary key, section_id integer not null references section on delete cascade,
  ver integer not null,
  content text not null check(json_valid(content)),
  hash text not null,
  file_sha256 text references attachment,
  milestone text check(milestone in ('auto','manual','submit','return','approve','restore','template')),
  created_by text not null,
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  unique(section_id, ver)
) strict;

create table flow_def(
  id integer primary key,
  report_type text not null, scope text not null check(scope in ('section','edition')),
  dept_code text, steps text not null check(json_valid(steps)),
  unique(report_type, scope, dept_code)
) strict;

create table approval(
  id integer primary key,
  target_type text not null check(target_type in ('section','edition')),
  target_id integer not null, ver integer not null,
  status text not null default 'pending' check(status in ('pending','approved','returned','cancelled')),
  cur_seq integer not null default 1,
  started_by text not null, started_at text not null, ended_at text
) strict;
create unique index approval_one_open on approval(target_type, target_id) where status = 'pending';

create table approval_step(
  id integer primary key, approval_id integer not null references approval,
  seq integer not null, assignee text not null,
  kind text not null default 'normal' check(kind in ('normal','extra')),
  action text check(action in ('approve','return')),
  acted_by text, proxy_for text, comment text, acted_at text
) strict;
create index step_inbox on approval_step(assignee) where action is null;

create table edition(
  id integer primary key, report_id integer not null references report,
  label text not null, section_vers text not null check(json_valid(section_vers)),
  docx_sha256 text, frozen_at text, unique(report_id, label)
) strict;

create table audit_log(
  id integer primary key,
  at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  actor text not null, action text not null, target_type text, target_id integer,
  detail text check(detail is null or json_valid(detail)), ip text
) strict;

create trigger al_no_upd before update on audit_log begin select raise(abort,'append-only'); end;
create trigger al_no_del before delete on audit_log begin select raise(abort,'append-only'); end;
create trigger sv_no_upd before update on section_version begin select raise(abort,'append-only'); end;
-- 版本只能隨節一起刪除（草稿期刪除整份報告時的 cascade）；節還在就不能刪
create trigger sv_no_del before delete on section_version
  when exists(select 1 from section where id=old.section_id)
begin select raise(abort,'append-only'); end;
create trigger ed_frozen before update on edition when old.frozen_at is not null
begin select raise(abort,'edition frozen'); end;
