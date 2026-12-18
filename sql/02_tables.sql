-- Step 9: tables, views and procedures. Run as admin after 01_create_database.sql.
USE IncidentsDB;
GO

------------------------------------------------------------------------------------------
-- stage: one day of activity, aggregated (what the worker reads from the stream files)
------------------------------------------------------------------------------------------
IF OBJECT_ID('stage.AccessDaily') IS NULL
CREATE TABLE stage.AccessDaily (
    day        INT         NOT NULL,
    user_name  VARCHAR(40) NOT NULL,
    src_comp   VARCHAR(20) NOT NULL,
    dst_comp   VARCHAR(20) NOT NULL,
    n          INT         NOT NULL,    -- access attempts on this path
    ntlm_net   INT         NOT NULL,    -- NTLM + Network + LogOn attempts (pass-the-hash signature)
    CONSTRAINT PK_AccessDaily PRIMARY KEY (day, user_name, src_comp, dst_comp)
);

IF OBJECT_ID('stage.UserDaily') IS NULL
CREATE TABLE stage.UserDaily (
    day         INT         NOT NULL,
    user_name   VARCHAR(40) NOT NULL,
    logins      INT         NOT NULL,
    n_dst       INT         NOT NULL,
    n_src       INT         NOT NULL,
    ntlm_share  FLOAT       NOT NULL,
    CONSTRAINT PK_UserDaily PRIMARY KEY (day, user_name)
);
GO

------------------------------------------------------------------------------------------
-- mem: the model's memory. Each pair is stored once, with the first day it was seen.
-- "Forget" a day = delete the rows with first_day >= that day (see dbo.usp_DeleteFromDay).
------------------------------------------------------------------------------------------
IF OBJECT_ID('mem.UserDst') IS NULL
CREATE TABLE mem.UserDst (
    user_name  VARCHAR(40) NOT NULL,
    dst_comp   VARCHAR(20) NOT NULL,
    first_day  INT         NOT NULL,
    CONSTRAINT PK_UserDst PRIMARY KEY (user_name, dst_comp)
);

IF OBJECT_ID('mem.UserSrc') IS NULL
CREATE TABLE mem.UserSrc (
    user_name  VARCHAR(40) NOT NULL,
    src_comp   VARCHAR(20) NOT NULL,
    first_day  INT         NOT NULL,
    CONSTRAINT PK_UserSrc PRIMARY KEY (user_name, src_comp)
);

IF OBJECT_ID('mem.SrcDst') IS NULL
CREATE TABLE mem.SrcDst (
    src_comp   VARCHAR(20) NOT NULL,
    dst_comp   VARCHAR(20) NOT NULL,
    first_day  INT         NOT NULL,
    CONSTRAINT PK_SrcDst PRIMARY KEY (src_comp, dst_comp)
);

IF OBJECT_ID('mem.SrcFirst') IS NULL
CREATE TABLE mem.SrcFirst (
    src_comp   VARCHAR(20) NOT NULL PRIMARY KEY,
    first_day  INT         NOT NULL
);
GO

-- Running sums per user for the z-scores, always computed from the daily table
CREATE OR ALTER VIEW mem.UserStats AS
SELECT user_name,
       CAST(COUNT(*) AS FLOAT)                AS k,
       SUM(LOG(1.0 + n_dst))                  AS s_dst,
       SUM(SQUARE(LOG(1.0 + n_dst)))          AS ss_dst,
       SUM(LOG(1.0 + n_src))                  AS s_src,
       SUM(SQUARE(LOG(1.0 + n_src)))          AS ss_src
FROM stage.UserDaily
GROUP BY user_name;
GO

-- Add one day (already in stage) to the memory: only the pairs never seen before
CREATE OR ALTER PROCEDURE mem.usp_AddDay @day INT
AS
BEGIN
    SET NOCOUNT ON;
    INSERT INTO mem.UserDst (user_name, dst_comp, first_day)
    SELECT DISTINCT a.user_name, a.dst_comp, @day
    FROM stage.AccessDaily AS a
    WHERE a.day = @day
      AND NOT EXISTS (SELECT 1 FROM mem.UserDst m WHERE m.user_name = a.user_name AND m.dst_comp = a.dst_comp);

    INSERT INTO mem.UserSrc (user_name, src_comp, first_day)
    SELECT DISTINCT a.user_name, a.src_comp, @day
    FROM stage.AccessDaily AS a
    WHERE a.day = @day
      AND NOT EXISTS (SELECT 1 FROM mem.UserSrc m WHERE m.user_name = a.user_name AND m.src_comp = a.src_comp);

    INSERT INTO mem.SrcDst (src_comp, dst_comp, first_day)
    SELECT DISTINCT a.src_comp, a.dst_comp, @day
    FROM stage.AccessDaily AS a
    WHERE a.day = @day
      AND NOT EXISTS (SELECT 1 FROM mem.SrcDst m WHERE m.src_comp = a.src_comp AND m.dst_comp = a.dst_comp);

    INSERT INTO mem.SrcFirst (src_comp, first_day)
    SELECT DISTINCT a.src_comp, @day
    FROM stage.AccessDaily AS a
    WHERE a.day = @day
      AND NOT EXISTS (SELECT 1 FROM mem.SrcFirst m WHERE m.src_comp = a.src_comp);
END;
GO

------------------------------------------------------------------------------------------
-- feat: features of every processed day (the training data for the nightly retrain)
------------------------------------------------------------------------------------------
IF OBJECT_ID('feat.UserFeatures') IS NULL
CREATE TABLE feat.UserFeatures (
    day                 INT         NOT NULL,
    user_name           VARCHAR(40) NOT NULL,
    logins              INT         NOT NULL,
    n_dst               INT         NOT NULL,
    n_src               INT         NOT NULL,
    ntlm_share          FLOAT       NOT NULL,
    ntlm_net_logons     FLOAT       NOT NULL,
    n_new_dst           INT         NOT NULL,
    n_new_rare_dst      INT         NOT NULL,
    n_new_src           INT         NOT NULL,
    n_dst_ntlm          INT         NOT NULL,
    n_new_dst_ntlm      INT         NOT NULL,
    n_new_src_ntlm      INT         NOT NULL,
    log_ntlm_net_logons FLOAT       NOT NULL,
    log_n_dst_ntlm      FLOAT       NOT NULL,
    log_n_new_dst_ntlm  FLOAT       NOT NULL,
    log_n_new_src_ntlm  FLOAT       NOT NULL,
    log_n_new_dst       FLOAT       NOT NULL,
    log_n_new_rare_dst  FLOAT       NOT NULL,
    log_n_new_src       FLOAT       NOT NULL,
    log_n_src           FLOAT       NOT NULL,
    n_hist_days         INT         NOT NULL,
    z_n_dst             FLOAT       NOT NULL,
    z_n_src             FLOAT       NOT NULL,
    CONSTRAINT PK_UserFeatures PRIMARY KEY (day, user_name)
);

IF OBJECT_ID('feat.SrcFeatures') IS NULL
CREATE TABLE feat.SrcFeatures (
    day                  INT         NOT NULL,
    src_comp             VARCHAR(20) NOT NULL,
    n_users              INT         NOT NULL,
    n_users_ntlm         INT         NOT NULL,
    n_new_users          INT         NOT NULL,
    n_new_users_ntlm     INT         NOT NULL,
    n_dst                INT         NOT NULL,
    n_dst_ntlm           INT         NOT NULL,
    n_new_dst            INT         NOT NULL,
    n_new_dst_ntlm       INT         NOT NULL,
    logins               FLOAT       NOT NULL,
    ntlm_net_logons      FLOAT       NOT NULL,
    src_age_days         INT         NOT NULL,
    log_n_users          FLOAT       NOT NULL,
    log_n_users_ntlm     FLOAT       NOT NULL,
    log_n_new_users      FLOAT       NOT NULL,
    log_n_new_users_ntlm FLOAT       NOT NULL,
    log_n_dst            FLOAT       NOT NULL,
    log_n_dst_ntlm       FLOAT       NOT NULL,
    log_n_new_dst        FLOAT       NOT NULL,
    log_n_new_dst_ntlm   FLOAT       NOT NULL,
    log_logins           FLOAT       NOT NULL,
    log_ntlm_net_logons  FLOAT       NOT NULL,
    ntlm_share           FLOAT       NOT NULL,
    CONSTRAINT PK_SrcFeatures PRIMARY KEY (day, src_comp)
);
GO

------------------------------------------------------------------------------------------
-- ml: what the worker produces every day
------------------------------------------------------------------------------------------
IF OBJECT_ID('ml.Runs') IS NULL
CREATE TABLE ml.Runs (
    day              INT          NOT NULL PRIMARY KEY,
    model_version    VARCHAR(40)  NOT NULL,
    access_attempts  INT          NOT NULL,
    users            INT          NOT NULL,
    computers        INT          NOT NULL,
    user_alerts      INT          NOT NULL,
    computer_alerts  INT          NOT NULL,
    seconds          FLOAT        NOT NULL,      -- processing time
    processed_at     DATETIME2(0) NOT NULL DEFAULT SYSUTCDATETIME()   -- UTC
);

IF OBJECT_ID('ml.UserScores') IS NULL
CREATE TABLE ml.UserScores (
    day          INT         NOT NULL,
    rank_in_day  INT         NOT NULL,
    user_name    VARCHAR(40) NOT NULL,
    score        FLOAT       NOT NULL,     -- raw Isolation Forest score of the user-day
    user_pct     FLOAT       NULL,         -- historical percentile of that score
    worst_src    VARCHAR(20) NULL,         -- most suspicious source computer the user came from
    src_pct      FLOAT       NULL,         -- historical percentile of that computer
    combined     FLOAT       NOT NULL,     -- final score (rule max)
    user_alert   BIT         NOT NULL,
    CONSTRAINT PK_UserScores PRIMARY KEY (day, user_name)
);

IF OBJECT_ID('ml.ComputerScores') IS NULL
CREATE TABLE ml.ComputerScores (
    day               INT         NOT NULL,
    rank_in_day       INT         NOT NULL,
    src_comp          VARCHAR(20) NOT NULL,
    score             FLOAT       NOT NULL,
    src_alert         BIT         NOT NULL,
    n_users_ntlm      INT         NOT NULL,
    n_new_users_ntlm  INT         NOT NULL,
    n_new_dst_ntlm    INT         NOT NULL,
    CONSTRAINT PK_ComputerScores PRIMARY KEY (day, src_comp)
);
GO

-- Every alert of every day, users and computers together (for the dashboard and Slack)
CREATE OR ALTER VIEW ml.Alerts AS
SELECT day, 'computer' AS kind, src_comp AS entity, rank_in_day, score,
       CAST(NULL AS VARCHAR(20)) AS via_computer, n_users_ntlm, n_new_users_ntlm
FROM ml.ComputerScores WHERE src_alert = 1
UNION ALL
SELECT day, 'user', user_name, rank_in_day, combined, worst_src, NULL, NULL
FROM ml.UserScores WHERE user_alert = 1;
GO

------------------------------------------------------------------------------------------
-- Undo: forget everything from @day on (to reprocess a day or after a test). Admin only.
------------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE dbo.usp_DeleteFromDay @day INT
AS
BEGIN
    SET NOCOUNT ON;
    BEGIN TRANSACTION;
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
