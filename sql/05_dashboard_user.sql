/* Step 11: read-only login for the dashboard.
   Run as admin (silvigattino). Replace the password before running, and put the same one
   in .env (DASHBOARD_PASSWORD). Before any commit, put the placeholder back. */
USE master;
GO
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = N'dashboard_IncidentsDB')
    CREATE LOGIN dashboard_IncidentsDB WITH PASSWORD = '<choose a strong password>',
         CHECK_POLICY = ON, DEFAULT_DATABASE = IncidentsDB;
GO

USE IncidentsDB;
GO
IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = N'dashboard_IncidentsDB')
    CREATE USER dashboard_IncidentsDB FOR LOGIN dashboard_IncidentsDB;
GO

-- Only SELECT, and only on the results (ml). No INSERT, UPDATE, DELETE or EXECUTE anywhere.
GRANT SELECT ON SCHEMA::ml TO dashboard_IncidentsDB;
GO

-- Check: what can it do? (should list only SELECT on ml)
SELECT pr.name AS who, pe.permission_name, pe.state_desc, s.name AS on_schema
FROM sys.database_permissions pe
JOIN sys.database_principals pr ON pr.principal_id = pe.grantee_principal_id
JOIN sys.schemas s ON s.schema_id = pe.major_id
WHERE pe.class_desc = 'SCHEMA' AND pr.name = N'dashboard_IncidentsDB';
GO
