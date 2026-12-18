/* Step 12: data drift. For every processed day and every feature the model uses, how much the
   day's distribution moved away from the training days (PSI, Population Stability Index).
   Run as admin (silvigattino). The worker can already write here (INSERT on the ml schema)
   and the dashboard can read it (SELECT on ml). */
USE IncidentsDB;
GO

IF OBJECT_ID('ml.Drift') IS NULL
CREATE TABLE ml.Drift (
    day            INT          NOT NULL,
    model_version  VARCHAR(40)  NOT NULL,   -- the model whose training days are the reference
    entity         VARCHAR(10)  NOT NULL,   -- 'user' or 'computer'
    feature        VARCHAR(40)  NOT NULL,
    psi            FLOAT        NOT NULL,   -- < 0.10 stable, 0.10-0.25 moderate, > 0.25 drift
    status         VARCHAR(10)  NOT NULL,
    mean_train     FLOAT        NOT NULL,
    mean_day       FLOAT        NOT NULL,
    computed_at    DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_Drift PRIMARY KEY (day, entity, feature)
);
GO

-- Undo also forgets the drift of the deleted days (same procedure as in 04, plus one line)
CREATE OR ALTER PROCEDURE dbo.usp_DeleteFromDay @day INT
AS
BEGIN
    SET NOCOUNT ON;
    BEGIN TRANSACTION;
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
