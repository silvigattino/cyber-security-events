/* Step 17b: temporary passwords and "Change password" in the dashboard.
   An admin creates a user with a temporary password (dashboard_user.py add <name> --temporary);
   on the first sign-in the dashboard asks for a new one before showing anything. Any user can
   change their own password later from the sidebar. Run as admin (silvigattino), after sql/10. */
USE IncidentsDB;
GO

IF COL_LENGTH('app.DashboardUsers', 'must_change_password') IS NULL
    ALTER TABLE app.DashboardUsers ADD must_change_password BIT NOT NULL
        CONSTRAINT DF_DashboardUsers_must_change DEFAULT 0;
GO

-- Same as in 10, plus must_change_password
CREATE OR ALTER PROCEDURE app.usp_GetLogin @username NVARCHAR(50)
AS
BEGIN
    SET NOCOUNT ON;
    SELECT password_hash, is_active, must_change_password,
           CAST(CASE WHEN locked_until > SYSUTCDATETIME() THEN 1 ELSE 0 END AS BIT) AS is_locked
    FROM app.DashboardUsers WHERE username = @username;
END
GO

-- Admin only: create a user or set a new password; @temporary = 1 forces a change at the next sign-in
CREATE OR ALTER PROCEDURE app.usp_SetDashboardUser @username NVARCHAR(50), @password_hash VARCHAR(200),
                                                   @temporary BIT = 0
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM app.DashboardUsers WHERE username = @username)
        UPDATE app.DashboardUsers
        SET password_hash = @password_hash, password_changed_at = SYSUTCDATETIME(), is_active = 1,
            failed_count = 0, locked_until = NULL, must_change_password = @temporary
        WHERE username = @username;
    ELSE
        INSERT INTO app.DashboardUsers (username, password_hash, must_change_password)
        VALUES (@username, @password_hash, @temporary);
END
GO

-- Dashboard: a signed-in user changes their own password (the dashboard checks the current one first)
CREATE OR ALTER PROCEDURE app.usp_ChangePassword @username NVARCHAR(50), @new_hash VARCHAR(200),
                                                 @client NVARCHAR(100)
AS
BEGIN
    SET NOCOUNT ON;
    BEGIN TRANSACTION;
        UPDATE app.DashboardUsers
        SET password_hash = @new_hash, password_changed_at = SYSUTCDATETIME(), must_change_password = 0
        WHERE username = @username AND is_active = 1;
        INSERT INTO app.LoginAttempts (username, result, client) VALUES (@username, 'password_changed', @client);
    COMMIT;
END
GO

GRANT EXECUTE ON app.usp_ChangePassword TO dashboard_IncidentsDB;
GO

SELECT username, is_active, must_change_password, last_login_at FROM app.DashboardUsers;
GO
