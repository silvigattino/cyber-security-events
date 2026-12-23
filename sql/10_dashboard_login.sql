/* Step 17: login for the dashboard (needed before publishing it with https on the internet).
   Users and password HASHES live here, never the passwords (scrypt, see intrusos/passwords.py).
   Every sign-in attempt, good or bad, is logged. 5 wrong passwords in a row lock the user 15 minutes.

   The dashboard login (dashboard_IncidentsDB) gets EXECUTE on two procedures only: it can check a
   user and record an attempt, but cannot read the tables, list users or change a password.
   Users are created or changed by an admin with scripts/dashboard_user.py.
   Run as admin (silvigattino), on the server. Times are UTC. */
USE IncidentsDB;
GO

IF SCHEMA_ID('app') IS NULL EXEC('CREATE SCHEMA app AUTHORIZATION dbo');
GO

IF OBJECT_ID('app.DashboardUsers') IS NULL
CREATE TABLE app.DashboardUsers (
    username             NVARCHAR(50)  NOT NULL CONSTRAINT PK_DashboardUsers PRIMARY KEY,
    password_hash        VARCHAR(200)  NOT NULL,
    is_active            BIT           NOT NULL DEFAULT 1,
    failed_count         INT           NOT NULL DEFAULT 0,     -- wrong passwords in a row
    locked_until         DATETIME2(0)  NULL,
    created_at           DATETIME2(0)  NOT NULL DEFAULT SYSUTCDATETIME(),
    password_changed_at  DATETIME2(0)  NOT NULL DEFAULT SYSUTCDATETIME(),
    last_login_at        DATETIME2(0)  NULL
);
GO

IF OBJECT_ID('app.LoginAttempts') IS NULL
CREATE TABLE app.LoginAttempts (
    attempt_id    BIGINT        IDENTITY CONSTRAINT PK_LoginAttempts PRIMARY KEY,
    username      NVARCHAR(50)  NOT NULL,
    result        VARCHAR(20)   NOT NULL,   -- ok, bad_password, unknown_user, locked, disabled
    client        NVARCHAR(100) NULL,       -- IP address, when the proxy passes it
    attempted_at  DATETIME2(0)  NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

-- Dashboard: what it needs to check a sign-in
CREATE OR ALTER PROCEDURE app.usp_GetLogin @username NVARCHAR(50)
AS
BEGIN
    SET NOCOUNT ON;
    SELECT password_hash, is_active,
           CAST(CASE WHEN locked_until > SYSUTCDATETIME() THEN 1 ELSE 0 END AS BIT) AS is_locked
    FROM app.DashboardUsers WHERE username = @username;
END
GO

-- Dashboard: log the attempt and keep the lock counters. Returns is_locked after this attempt.
CREATE OR ALTER PROCEDURE app.usp_RecordLogin @username NVARCHAR(50), @result VARCHAR(20), @client NVARCHAR(100)
AS
BEGIN
    SET NOCOUNT ON;
    BEGIN TRANSACTION;
        IF @result = 'ok'
            UPDATE app.DashboardUsers SET failed_count = 0, locked_until = NULL, last_login_at = SYSUTCDATETIME()
            WHERE username = @username;
        ELSE IF @result = 'bad_password'
            UPDATE app.DashboardUsers
            SET failed_count = CASE WHEN failed_count + 1 >= 5 THEN 0 ELSE failed_count + 1 END,
                locked_until = CASE WHEN failed_count + 1 >= 5 THEN DATEADD(MINUTE, 15, SYSUTCDATETIME())
                                    ELSE locked_until END
            WHERE username = @username;
        INSERT INTO app.LoginAttempts (username, result, client) VALUES (@username, @result, @client);
    COMMIT;
    SELECT CAST(CASE WHEN locked_until > SYSUTCDATETIME() THEN 1 ELSE 0 END AS BIT) AS is_locked
    FROM app.DashboardUsers WHERE username = @username;
END
GO

-- Admin only (no GRANT): create a user or set a new password. Also unlocks and re-enables.
CREATE OR ALTER PROCEDURE app.usp_SetDashboardUser @username NVARCHAR(50), @password_hash VARCHAR(200)
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM app.DashboardUsers WHERE username = @username)
        UPDATE app.DashboardUsers
        SET password_hash = @password_hash, password_changed_at = SYSUTCDATETIME(),
            is_active = 1, failed_count = 0, locked_until = NULL
        WHERE username = @username;
    ELSE
        INSERT INTO app.DashboardUsers (username, password_hash) VALUES (@username, @password_hash);
END
GO

GRANT EXECUTE ON app.usp_GetLogin    TO dashboard_IncidentsDB;
GRANT EXECUTE ON app.usp_RecordLogin TO dashboard_IncidentsDB;
GO

-- Check: users (no hashes) and the last attempts
SELECT username, is_active, failed_count, locked_until, created_at, last_login_at FROM app.DashboardUsers;
SELECT TOP 20 * FROM app.LoginAttempts ORDER BY attempt_id DESC;
GO
