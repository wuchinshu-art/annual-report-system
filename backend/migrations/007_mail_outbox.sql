-- 郵件通知：動作與通知在同一個交易裡寫入，背景執行緒再寄出（郵件伺服器有問題不影響簽核）
create table mail_outbox(
  id integer primary key,
  event text not null,                 -- assign / submit / next / approved / returned / extra / withdrawn / edition_*
  account text,                        -- 收件人帳號
  to_addr text not null,
  subject text not null,
  body text not null,
  created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  sent_at text,
  attempts integer not null default 0,
  last_error text
) strict;
create index mail_pending on mail_outbox(id) where sent_at is null;
