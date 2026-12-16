-- Step 9: database for the lateral movement detector (safe to run more than once)
-- Run as admin in SSMS, connected to localhost,1433.
IF DB_ID('IncidentsDB') IS NULL
    CREATE DATABASE IncidentsDB;
GO

USE IncidentsDB;
GO
-- One schema per kind of data
IF SCHEMA_ID('stage') IS NULL EXEC('CREATE SCHEMA stage');   -- daily activity (input)
IF SCHEMA_ID('mem')   IS NULL EXEC('CREATE SCHEMA mem');     -- the model's memory (history)
IF SCHEMA_ID('feat')  IS NULL EXEC('CREATE SCHEMA feat');    -- features (training data)
IF SCHEMA_ID('ml')    IS NULL EXEC('CREATE SCHEMA ml');      -- scores and alerts (output)
GO
