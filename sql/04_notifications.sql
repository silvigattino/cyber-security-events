/* Step 10: log of the alert emails, so it is visible in SSMS what was sent and when.
   Run as admin (silvigattino). The worker user can already write here: in 03 it got
   INSERT on the whole ml schema, and that covers new tables too. */
USE IncidentsDB;
GO

CREATE TABLE ml.Notifications (
    id               INT IDENTITY(1,1) PRIMARY KEY,
    day              INT            NOT NULL,
    channel          VARCHAR(20)    NOT NULL,          -- 'email' (Slack, Teams... could come later)
    recipients       NVARCHAR(400)  NOT NULL,
    user_alerts      INT            NOT NULL,
    computer_alerts  INT            NOT NULL,
    status           VARCHAR(10)    NOT NULL,          -- 'sent' or 'failed'
    error            NVARCHAR(1000) NULL,
    sent_at          DATETIME2      NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

-- Undo also forgets the notifications of the deleted days (same procedure as in 02, plus one line)
CREATE OR ALTER PROCEDURE dbo.usp_DeleteFromDay @day INT
AS
BEGIN
    SET NOCOUNT ON;
    BEGIN TRANSACTION;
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
