-- Step 9: service account for the worker, with least privilege. Run as admin.
-- Replace the password before running, and put the same one in .env (DB_PASSWORD).
USE master;
GO
IF SUSER_ID('worker_IncidentsDB') IS NULL
    CREATE LOGIN worker_IncidentsDB WITH PASSWORD = '<choose a strong password>';
GO

USE IncidentsDB;
GO
IF USER_ID('worker_IncidentsDB') IS NULL
    CREATE USER worker_IncidentsDB FOR LOGIN worker_IncidentsDB;
GO

-- Reads and writes the daily data, features and results; reads the memory.
GRANT SELECT, INSERT ON SCHEMA::stage TO worker_IncidentsDB;
GRANT SELECT, INSERT ON SCHEMA::feat  TO worker_IncidentsDB;
GRANT SELECT, INSERT ON SCHEMA::ml    TO worker_IncidentsDB;
GRANT SELECT         ON SCHEMA::mem   TO worker_IncidentsDB;
-- The memory only changes through the procedure (it cannot touch mem tables directly)
GRANT EXECUTE ON mem.usp_AddDay TO worker_IncidentsDB;
GO
