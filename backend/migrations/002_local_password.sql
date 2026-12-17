-- 本機密碼：admin 建帳號時可設初始密碼；有本機密碼的帳號不走 AD。
alter table app_user add column password_hash text;                       -- scrypt$n$r$p$salt$hash；null = 用 AD（開發模式不驗）
alter table app_user add column must_change_pw integer not null default 0; -- 1 = admin 設定或重設後，下次登入必須改密碼
alter table app_user add column failed_logins integer not null default 0;
alter table app_user add column locked_until text;                         -- 連續輸錯後鎖定到這個時間
