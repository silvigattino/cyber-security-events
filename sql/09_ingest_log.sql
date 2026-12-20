/* Step 16: arrival log. The model scores whole days, so results appear once a day; this table
   shows the day in progress: one row per 15-minute batch file as soon as it lands.
   The worker writes it (INSERT on stage, already granted); the dashboard reads it (granted here).
   Run as admin (silvigattino), on the server. */
USE IncidentsDB;
GO

IF OBJECT_ID('stage.IngestLog') IS NULL
CREATE TABLE stage.IngestLog (
    day              INT          NOT NULL,
    batch            CHAR(4)      NOT NULL,   -- simulated start time of the batch, HHMM
    access_attempts  INT          NOT NULL,   -- real-user access attempts in the batch
    users            INT          NOT NULL,
    src_computers    INT          NOT NULL,
    logged_at        DATETIME2(0) NOT NULL DEFAULT SYSUTCDATETIME(),   -- UTC
    CONSTRAINT PK_IngestLog PRIMARY KEY (day, batch)
);
GO

-- The dashboard may read this one stage table (and nothing else in stage)
GRANT SELECT ON stage.IngestLog TO dashboard_IncidentsDB;
GO

-- Undo also forgets the arrival log of the deleted days (same procedure as in 07, plus one line)
CREATE OR ALTER PROCEDURE dbo.usp_DeleteFromDay @day INT
AS
BEGIN
    SET NOCOUNT ON;
    BEGIN TRANSACTION;
        DELETE FROM stage.IngestLog     WHERE day >= @day;
        DELETE FROM ml.Drift            WHERE day >= @day;
        DELETE FROM ml.Notifications    WHERE day >= @day;
        DELETE FROM ml.UserScores       WHERE day >= @day;
        DELETE FROM ml.ComputerScores   WHERE day >= @day;
        DELETE FROM ml.Runs             WHERE day >= @day;
        DELETE FROM feat.UserFeatures   WHERE day >= @day;
        DELETE FROM feat.SrcFeatures    WHERE day >= @day;
        DELETE FROM mem.UserDst         WHERE first_day >= @day;
        DELETE FROM mem.UserSrc         WHERE first_day >= @day;
        DELETE FROM mem.SrcDst          WHERE first_day >= @day;
        DELETE FROM mem.SrcFirst        WHERE first_day >= @day;
        DELETE FROM stage.AccessDaily   WHERE day >= @day;
        DELETE FROM stage.UserDaily     WHERE day >= @day;
    COMMIT;
END;
GO

-- Check: the day in progress, hour by hour
-- SELECT day, LEFT(batch, 2) AS hour, SUM(access_attempts) AS access_attempts, COUNT(*) AS batches
-- FROM stage.IngestLog WHERE day = (SELECT MAX(day) FROM stage.IngestLog)
-- GROUP BY day, LEFT(batch, 2) ORDER BY hour;
