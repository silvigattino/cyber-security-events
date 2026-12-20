/* Step 15: after restoring IncidentsDB on a new server, reconnect its service logins.
   A backup carries the database USERS (worker_IncidentsDB, dashboard_IncidentsDB) and their
   permissions, but not the server LOGINS. Without a login the user is "orphaned" and cannot connect.
   This script creates both logins on the new server and links them to the existing users.
   Run as admin AFTER the restore. Put the same passwords that are in .env (DB_PASSWORD and
   DASHBOARD_PASSWORD), run, and close WITHOUT saving: the repository keeps the placeholders. */
USE master;
GO
IF SUSER_ID('worker_IncidentsDB') IS NULL
    CREATE LOGIN worker_IncidentsDB WITH PASSWORD = '<worker password>',
         DEFAULT_DATABASE = IncidentsDB;
IF SUSER_ID('dashboard_IncidentsDB') IS NULL
    CREATE LOGIN dashboard_IncidentsDB WITH PASSWORD = '<dashboard password>',
         DEFAULT_DATABASE = IncidentsDB;
GO

USE IncidentsDB;
GO
-- Link each database user to the new login (keeps all its GRANTs)
ALTER USER worker_IncidentsDB    WITH LOGIN = worker_IncidentsDB;
ALTER USER dashboard_IncidentsDB WITH LOGIN = dashboard_IncidentsDB;
GO

-- Check: both users must show a login (orphaned = 0)
SELECT dp.name AS db_user, sp.name AS server_login,
       CASE WHEN sp.sid IS NULL THEN 1 ELSE 0 END AS orphaned
FROM sys.database_principals dp
LEFT JOIN sys.server_principals sp ON sp.sid = dp.sid
WHERE dp.name IN (N'worker_IncidentsDB', N'dashboard_IncidentsDB');
GO
