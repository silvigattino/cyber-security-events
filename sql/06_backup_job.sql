/* Daily backup of every user database, scheduled with SQL Server Agent.
   Run as admin (silvigattino) AFTER enabling the Agent in the container:
       docker exec -u root sqlserver /opt/mssql/bin/mssql-conf set sqlagent.enabled true
       docker exec -u root sqlserver bash -c "mkdir -p /var/opt/mssql/backup && chown mssql:mssql /var/opt/mssql/backup"
       docker restart sqlserver
   One folder per database and one file per weekday (backup/IncidentsDB/IncidentsDB_Mon.bak, ...):
   each file overwrites last week's,
   so the last 7 days are always kept with nothing to clean up by hand.
   History of every backup: msdb.dbo.backupset (query at the end). */
USE master;
GO

-- 1) The procedure that does the work (can also be run by hand: EXEC dbo.usp_BackupAllDatabases;)
CREATE OR ALTER PROCEDURE dbo.usp_BackupAllDatabases
    @folder NVARCHAR(200) = N'/var/opt/mssql/backup/'
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @name SYSNAME, @file NVARCHAR(400), @failed NVARCHAR(MAX) = N'';
    DECLARE @weekday NVARCHAR(3) = FORMAT(GETDATE(), 'ddd', 'en-US');   -- Mon, Tue, ...

    DECLARE dbs CURSOR LOCAL FAST_FORWARD FOR
        SELECT name FROM sys.databases
        WHERE database_id > 4                 -- skip master, tempdb, model, msdb
          AND state_desc = 'ONLINE'
        ORDER BY name;
    OPEN dbs;
    FETCH NEXT FROM dbs INTO @name;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        SET @file = @folder + @name + N'/' + @name + N'_' + @weekday + N'.bak';
        BEGIN TRY
            DECLARE @dir NVARCHAR(400) = @folder + @name;
            EXEC master.dbo.xp_create_subdir @dir;   -- one folder per database (no error if it exists)
            BACKUP DATABASE @name TO DISK = @file WITH INIT, COMPRESSION, CHECKSUM, STATS = 50;
            PRINT CONCAT(N'OK: ', @name, N' -> ', @file);
        END TRY
        BEGIN CATCH                           -- one failure does not stop the others
            SET @failed += CONCAT(@name, N' (', ERROR_MESSAGE(), N') ');
        END CATCH;
        FETCH NEXT FROM dbs INTO @name;
    END;
    CLOSE dbs; DEALLOCATE dbs;

    IF @failed <> N''                         -- the job shows as failed in its history
        THROW 50001, @failed, 1;
END;
GO

-- 2) The Agent job: every night at 07:00 UTC (the container clock) = 02:00 in New York
USE msdb;
GO
IF EXISTS (SELECT 1 FROM msdb.dbo.sysjobs WHERE name = N'Daily backup')
    EXEC msdb.dbo.sp_delete_job @job_name = N'Daily backup';
GO
EXEC msdb.dbo.sp_add_job
    @job_name = N'Daily backup',
    @description = N'Backup of every user database, one file per weekday (last 7 days kept).';
EXEC msdb.dbo.sp_add_jobstep
    @job_name = N'Daily backup',
    @step_name = N'Backup all user databases',
    @subsystem = N'TSQL',
    @database_name = N'master',
    @command = N'EXEC dbo.usp_BackupAllDatabases;';
EXEC msdb.dbo.sp_add_schedule
    @schedule_name = N'Every night 07:00 UTC',
    @freq_type = 4,              -- daily
    @freq_interval = 1,          -- every 1 day
    @active_start_time = 070000; -- HHMMSS
EXEC msdb.dbo.sp_attach_schedule @job_name = N'Daily backup', @schedule_name = N'Every night 07:00 UTC';
EXEC msdb.dbo.sp_add_jobserver @job_name = N'Daily backup';
GO

-- 3) Test it now, without waiting for the night:
--    EXEC msdb.dbo.sp_start_job @job_name = N'Daily backup';
-- 4) See what was backed up (newest first):
--    SELECT TOP 20 database_name, backup_finish_date, CAST(compressed_backup_size / 1048576.0 AS DECIMAL(10,1)) AS size_mb,
--           physical_device_name
--    FROM msdb.dbo.backupset b JOIN msdb.dbo.backupmediafamily m ON m.media_set_id = b.media_set_id
--    ORDER BY backup_finish_date DESC;
