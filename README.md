# Network Intruders: Unsupervised Detection of Lateral Movement in the LANL Authentication Logs

Unsupervised anomaly detection on **384 million real user authentication events** (58 days of the Los Alamos National Laboratory enterprise network), evaluated against a red team campaign that was never used for training.

**Headline result:** user-level models (Isolation Forest, PCA, dense and LSTM autoencoders, LSTM forecaster) find at most half of the compromised user-days in an analyst's daily top 100. Changing the point of view to the **source computer** raises coverage to **84%** while reviewing only 10 computers per day, and a single combined alert list places **86%** of the compromised user-days in the daily top 100 (median rank 31 out of ~9,000).

![Coverage vs daily review budget](images/11c_coverage_vs_budget.png)

---

## Contents
1. [Dataset](#dataset)
2. [Approach](#approach)
3. [Environment](#environment)
4. [Repository structure](#repository-structure)
5. [Pipeline and findings](#pipeline-and-findings)
6. [Results](#results)
7. [Conclusions](#conclusions)
8. [Limitations and future work](#limitations-and-future-work)
9. [Production system](#production-system)
10. [How to reproduce](#how-to-reproduce)

---

## Dataset
**LANL Comprehensive, Multi-Source Cyber-Security Events** (A. D. Kent, Los Alamos National Laboratory, 2015, CC0): <https://csr.lanl.gov/data/cyber1/>

| File | Content | Size |
|---|---|---|
| `auth.txt.gz` | 1.05 billion authentication events: `time, src_user@domain, dst_user@domain, src_computer, dst_computer, auth_type, logon_type, orientation, success` | 7.2 GB compressed |
| `redteam.txt.gz` | 749 authentication events performed by a red team: `time, user@domain, src_computer, dst_computer` | 4.7 KB |

Red team labels are used **only for evaluation**. All models are trained without labels.

**Scope decisions**
- **Machine accounts (`C...$`) and `ANONYMOUS` are excluded.** All 749 red team events use real user accounts (`U...@DOM1`), so no labelled attack is lost. Machine accounts are automated services with very different behavior and most of the volume; mixing them in would blur the "normal" baseline. Result: 384,702,909 user logins.
- **Users are identified by the name before `@`.** 9,508 of the 9,652 usernames seen with the unresolved domain `?` also appear with a real domain; they are failed attempts of the same users. This reduces 50,518 account strings to **11,666 real users**.
- **Activity counts use only access attempts** (`LogOn`, `TGS`, `TGT`); `LogOff` rows (36%) are not access attempts.

---

## Approach
- **Out-of-core processing:** the 7.2 GB gzip is converted once to Parquet in chunks; all aggregations run in **DuckDB** directly on disk.
- **Two units of analysis:** user-day (Steps 4-10) and source computer-day (Step 11), combined into one alert list (Step 13).
- **Walk-forward temporal validation:** every model is trained only on days before the scored day (daily for Isolation Forest and PCA, weekly retraining for neural models). Scalers and alert thresholds are fitted on training data only. There is no look-ahead.
- **Alert rule:** 99.5th percentile of the training anomaly scores (about 0.5% of user-days).
- **Metrics:** ROC-AUC, **Average Precision** (the meaningful one with 0.04% positives), recall at the alert threshold, false alarms per day (on attack days, no-attack days and the failure-spike days 41-50), rank of attacked user-days within their day, share in the daily top 50 / top 100, and attack days with at least one detection.

---

## Environment
| Package | Use |
|---|---|
| pandas, numpy, pyarrow | data handling and Parquet |
| duckdb | out-of-core SQL on the Parquet files |
| scikit-learn | Isolation Forest, PCA, scaling, metrics |
| torch (CPU) | dense autoencoder, LSTM autoencoder, LSTM forecaster |
| matplotlib, seaborn | plots |

```bash
pip install pandas pyarrow duckdb scikit-learn torch matplotlib seaborn
```

> **Why PyTorch and not Keras/TensorFlow:** on the development machine (Windows 11), **Smart App Control** blocked unsigned native libraries used by TensorFlow and Keras 3 (`ml_dtypes`). PyTorch loads normally, so the neural models were written in PyTorch. All data stays local.

Everything runs on a CPU laptop: the slowest neural model (LSTM autoencoder) trains in about 6.5 minutes for the whole walk-forward run.

---

## Repository structure
```
.
├── 01_auth_to_parquet.py      # one-off conversion of auth.txt.gz to Parquet (chunked)
├── 01_exploration.ipynb       # full pipeline: EDA, features, models, evaluation
├── images/                    # figures used in this README
├── README.md
├── intrusos/                  # production package (features, models, SQL access)
├── scripts/                   # train, replay (feeder), worker, notify, drift, migration
├── api/                       # FastAPI scoring service (Dockerfile)
├── dashboard/                 # Streamlit dashboard
├── sql/                       # SQL Server scripts 01-07
├── tests/                     # pytest for ingestion and the API
├── samples/                   # small raw-event sample of day 9
├── Dockerfile, Dockerfile.worker, docker-compose.yml, .env.example
└── data/                      # not versioned (see .gitignore)
    ├── auth.txt.gz            # download from LANL
    ├── redteam.txt.gz         # download from LANL
    ├── auth_users.parquet     # Step 1 output (2.8 GB)
    ├── uds.parquet            # user / day / source / destination table (6.6M rows)
    ├── user_day_metrics.parquet, features_user_day.parquet, features_src_day.parquet
    └── scores_*.parquet       # walk-forward scores of every model
```

---

## Pipeline and findings

### Step 0-1. Red team labels and Parquet conversion
749 red team events, 104 compromised users, 4 source computers, days 2-30. The main foothold, **C17693**, originates 701 events (94%).
The converter reads the whole gzip without errors (download complete): **384.7M user logins**, the full 58 days, 97.44% success rate.

![Red team events by day and hour](images/00_redteam_by_day_hour.png)

### Step 2. Exploratory data analysis
**2a. Activity over time.** Clear weekly cycle (weekdays 6-10M logins, weekends ~4M) and working hours 7:00-16:00 over a constant night baseline. The failure rate is ~1% until day 30 and spikes on **days 41-50 (up to 9.3%)**, outside the red team window: a system-wide event that any failure-based feature must survive.

![Activity by day and hour](images/02a_activity_by_day_hour.png)

**2b. Users and servers.** Heavy-tailed activity: the median user has 36 logins and 2 servers; the top user has 16.6M. **U66**, the most targeted user (118 red team events), is the 2nd most active account, so attacks hide in a lot of noise. A few hub servers (domain controllers) are used by ~19k users each.

![Users and servers](images/02b_users_servers_distributions.png)

**2c. Authentication and failures.** Missing values are encoded as `?` (56% of `auth_type`). NTLM is 3.1% of logins with 7.3% failures; Kerberos TGT requests fail 34% of the time. The "failure-only accounts" are the same users with an unresolved domain (see scope decisions).

![Authentication and logon types](images/02c_auth_logon_types.png)

**2d. Correlation (Spearman, user-day).** `failures`, `fail_rate` and `unknown_domain_share` are redundant (ρ 0.90-0.99); `night_share` and `ntlm_share` are independent signals.

![Spearman correlation](images/02d_spearman_correlation.png)

### Step 3. Cross with red team events
701 of 749 events are matched to an authentication record. **All of them are `LogOn` + `NTLM` + `Network`**: the signature of lateral movement with stolen credentials (pass-the-hash). 43.7% reach a server the user had never accessed. Attacked user-days have more servers, more source computers (7 vs 1), some failures and more NTLM; night activity does not change. Only **176 of 429,689 user-days (0.041%)** are attacked.

![Attacked vs normal user-days](images/03_attacked_vs_normal.png)

### Step 4. Feature engineering (user-day)
429,689 user-days with volume, novelty (new servers, new rare servers, new source computers), NTLM, time, diversity and deviation-from-own-history features, all computed from previous days only.

### Step 5. Isolation Forest
With all 17 features: AUC 0.881, AP 0.0126, recall 20.9%, ~31 false alarms/day.
**5b. Focused features.** Adding three features that **combine NTLM with novelty** (new servers / new source computers reached via NTLM) and keeping only the 11 lateral-movement features raises recall to **32.6%** and **halves false alarms** (16.7/day).

![Focused Isolation Forest](images/05b_iforest_focused.png)

### Step 6. PCA reconstruction distance
The weakest model (AP 0.006 with focused features). NTLM and novelty features rise **together** during an attack, along a direction PCA already learned as normal, so the reconstruction error stays low.

### Step 7. Dense autoencoder (PyTorch)
`11 → 8 → 4 → 8 → 11`, ReLU, MSE, Adam, early stopping, weekly retraining. Clearly better than PCA (non-linearity matters) but below Isolation Forest (AP 0.024).
**7b.** With up to 100 epochs, detection got **worse** (AP 0.024 → 0.013): better reconstruction is not better detection.

![Dense autoencoder](images/07_dense_autoencoder.png)

### Step 8. LSTM autoencoder over 7-day windows
Each sample is the user's last 7 calendar days (11 features + `active` flag); encoder LSTM (16 units) → repeated summary → decoder LSTM → dense output; scored on the last day. Trained on a 3,000-user subset, scored on all users. **Best Average Precision among user-day models (0.039)** and the most robust to the failure spike. **8b.** 100 epochs again made it worse.

![LSTM autoencoder](images/08_lstm_autoencoder.png)

### Step 9. LSTM next-day forecaster
Predicts day *d* from days *d-6..d-1*. Below the LSTM autoencoder (AP 0.027): novelty is inherently unpredictable even for normal users.

### Step 10. Comparison of the five user-day models
The best models find **the same** attacks: in each day's top 100, Isolation Forest finds 80 attacked user-days and the LSTM autoencoder 72, with 66 shared; together **86 of 172 (50%)**. The other half (quiet attacks: a few NTLM logons in busy accounts) is invisible to every user-day model.

![Model comparison](images/10_model_comparison.png)

### Step 11. Source-computer view
Unit: source computer-day (512,096 rows, 15,783 computers). Features: distinct users and **new users** authenticating from the computer (all / via NTLM), distinct and new destination servers, NTLM volume. Same Isolation Forest and walk-forward protocol.
The foothold C17693 ranks **1st** of ~9,000 computers on the burst days. Reviewing the users of the **top 10 computers per day** covers **84.3%** of the attacked user-days; together with the user-day models, **93.6%**.

### Step 13. Single combined alert list
Each user-day gets its own score and the score of the most suspicious computer it used via NTLM that day; both are converted to percentiles and combined with **max** or **mean** (rules fixed in advance). **13b.** Normalizing against all previous days (historical percentile) instead of within the day keeps the intensity of heavy attack days and improves the result.

---

## Results

### User-day models (Step 10)
| Metric | Isolation Forest | PCA | Dense AE | LSTM AE | LSTM forecast |
|---|---|---|---|---|---|
| ROC-AUC | **0.959** | 0.812 | 0.943 | 0.953 | 0.939 |
| Average Precision | 0.0317 | 0.0060 | 0.0243 | **0.0389** | 0.0268 |
| Recall at 99.5% threshold | **32.6%** | 8.7% | 20.4% | 30.2% | 29.1% |
| False alarms/day, no-attack days | **16.7** | 33.4 | 18.9 | 17.7 | 18.4 |
| False alarms/day, days 41-50 | 19.7 | 35.8 | 24.4 | **18.5** | 22.9 |
| Median rank of attacked user-days | **120** | 1,102 | 268 | 180 | 217 |
| Attacked user-days in daily top 100 | **46.5%** | 15.1% | 33.7% | 41.9% | 41.3% |
| Attack days with ≥1 detection | **70.6%** | 41.2% | 64.7% | 58.8% | 47.1% |

### Source-computer view (Step 11)
| Computers reviewed per day | Coverage of attacked user-days | With user-day models |
|---|---|---|
| 1 | 65.1% | 79.7% |
| **10** | **84.3%** | **93.6%** |
| 50 | 89.5% | 96.5% |
| *User-day models only (top 100)* | | *50.0%* |

Source-day Isolation Forest: Average Precision **0.149** (~4x the best user-day model).

### Combined alert list (Step 13b, historical percentiles)
| Metric | User-day IF | **Combined (max)** | Combined (mean) |
|---|---|---|---|
| Average Precision | 0.0259 | **0.1899** | 0.0726 |
| Median rank of attacked user-days | 120 | **31.5** | 68.5 |
| Attacked user-days in daily top 100 | 46.5% | **86.1%** | 54.7% |
| Attack days with a hit in the top 100 | 94.1% | 76.5% | **100%** |

- **Max rule:** best list to find as many compromised accounts as possible.
- **Mean rule:** never misses an attack day, best for early detection of the intrusion.

---

## Conclusions
1. **Feature design mattered more than model choice.** Combining NTLM with novelty and dropping weak features gave the largest single gain among user-day models (recall 21% → 33%, false alarms halved).
2. **Does the autoencoder beat Isolation Forest?** Not clearly. The LSTM autoencoder has the best Average Precision and is the most robust to the failure spike; Isolation Forest wins on recall, ranking and attack days detected. The dense autoencoder does not beat it; PCA is the weakest because it is linear.
3. **Does modeling time help?** Yes, within the same family: the 7-day LSTM autoencoder improves every metric over the single-day dense autoencoder. Next-day forecasting helps less because novelty is unpredictable.
4. **Better reconstruction is not better detection.** Training both autoencoders longer made detection worse. Neural hyperparameters must be chosen by detection metrics, not by reconstruction loss.
5. **The unit of analysis is the key decision.** Seen per user, half of the attacks are invisible. Seen per source computer, the attacker's foothold stands out because it authenticates as many different users via NTLM. Combining both views places 86% of the compromised user-days in the analyst's daily top 100.

## Limitations and future work
**Limitations**
- Only one labelled red team campaign (749 events, 4 source computers, days 2-30); results may not generalize to other attack styles.
- Single-user logons from secondary footholds remain invisible with authentication logs alone.
- No hyperparameter search was run, on purpose: labels lie in the same days used for evaluation, so tuning on them would inflate results.
- Neural models were trained on a 3,000-user subset (LSTM) and retrained weekly for speed.

**Future work**
- Score each user → server pair or each logon individually (in this project that information was only used to build user-day and computer-day features).
- Add other LANL sources (process and network flow logs) to catch single-user lateral movement.
- Tune hyperparameters with a clean protocol (tune on early days, report on later days).

---

## Production system
The notebook proves the method; the production side runs it **day by day, as if the logs were arriving live**, starting from the model trained on days 1-8. Everything that persists (activity, memory of the past days, features, scores, alerts, emails sent, drift) lives in **SQL Server tables**, not in folders of files, so it can be queried, audited and backed up in one place.

```
replay.py (feeder) ──> landing folder ──> worker.py ──> SQL Server (IncidentsDB) ──> dashboard (Streamlit)
  raw LANL events,       15-minute files      features + scores,        stage · mem · feat · ml        read-only login
  in real time           + dayNN.done         drift, email alert   └──> email to the security team (SMTP)
```

| Piece | What it does |
|---|---|
| `intrusos/` | Production package: event cleaning, features with memory, both Isolation Forests, combination of scores, SQL access (pyodbc) |
| `scripts/train.py` | Trains both models and saves a versioned folder `models/<date>_day<N>/` (model + `meta.json` with features, thresholds and training days) |
| `scripts/replay.py` | **Feeder.** Replays the raw events of each day in time order as 15-minute batch files and writes `dayNN.done` when the day is complete. `--follow` plays one day after another, `--speed 1` is real time, `--speed 0` as fast as possible |
| `scripts/worker.py` | **Worker.** When a day is complete it computes the features with the memory of previous days, scores users and source computers, and writes everything to SQL Server in one transaction. Then it computes drift and sends the email |
| `scripts/notify.py` | HTML email with the day's summary, top 10 computers and top 10 users. Every attempt is logged in `ml.Notifications`; a day is never sent twice |
| `scripts/drift.py` | Data drift per day and feature with the **PSI** against the training days (< 0.10 stable, 0.10-0.25 moderate, > 0.25 drift), saved in `ml.Drift` |
| `dashboard/app.py` | Streamlit dashboard: daily metrics, computers in alert (already known vs new today), users in alert grouped by computer, alerts per day, data drift heatmap, search by user or computer, emails sent |
| `api/main.py` | FastAPI scoring service (`/health`, `/model-info`, `/score`, `/score/file`), protected with an `X-API-Key` header and deployed to **Azure Container Apps** |
| `sql/` | Database, schemas and tables, least-privilege logins, backup job and drift table (see below) |

### Database (SQL Server 2022)
| Schema | Content |
|---|---|
| `stage` | The day's activity, aggregated (`AccessDaily`, `UserDaily`) |
| `mem` | The memory: which servers each user and computer has already used (`usp_AddDay` adds one day) |
| `feat` | Features of every user-day and computer-day |
| `ml` | `Runs`, `UserScores`, `ComputerScores`, the `Alerts` view, `Notifications` and `Drift` |

| Script | Purpose |
|---|---|
| `01_create_database.sql`, `02_tables.sql` | Database, schemas, tables, views and procedures (`dbo.usp_DeleteFromDay` rolls back from a given day) |
| `03_worker_user.sql` | Login for the worker: read and insert only, no delete |
| `04_notifications.sql` | Email log |
| `05_dashboard_user.sql` | Read-only login for the dashboard (`SELECT` on schema `ml` only) |
| `06_backup_job.sql` | SQL Server Agent job **Daily backup**: compressed, checksummed full backup of every user database, one subfolder per database and one file per weekday (7-day rotation) |
| `07_drift.sql` | Drift table |

Passwords are never stored in the repository: the SQL scripts carry a placeholder, and the containers read them from a local `.env` file (see `.env.example`).

### Run it with Docker Compose
The whole live side (worker, feeder and dashboard) runs in Linux containers from one image (`Dockerfile.worker`: Python + Microsoft ODBC Driver 18). SQL Server runs in its own container on the same machine and is reached through `host.docker.internal`.

```bash
cp .env.example .env                 # fill in the SQL logins, SMTP account and recipients
# once, in SSMS as admin: sql/01 ... sql/07 (put a password in 03 and 05, run, don't save)
docker compose up -d --build         # worker + feeder + dashboard
docker compose logs -f worker        # follow the processing
docker compose run --rm worker scripts/drift.py --all    # one-off script
```
Dashboard: <http://localhost:8501>.

> **Why Docker on Windows:** Smart App Control blocks the native libraries of scikit-learn on the development machine, so all scoring runs in Linux containers.

### Next steps
- Move SQL Server, the containers and the dashboard to a dedicated always-on server, with private access over Tailscale and a public HTTPS dashboard with sign-in.
- Retrain from the SQL tables when drift persists over several working days, and export the memory to the API.
- Move passwords from `.env` to a secret store (Windows Credential Manager or Azure Key Vault).

---

## How to reproduce
1. Download `auth.txt.gz` and `redteam.txt.gz` from <https://csr.lanl.gov/data/cyber1/> into `data/`.
2. Install the packages listed in [Environment](#environment).
3. Set `DATA` in `01_auth_to_parquet.py` and in the notebook to your `data/` folder.
4. Run `python 01_auth_to_parquet.py` once (reads the 7.2 GB gzip in chunks and writes `data/auth_users.parquet`).
5. Run `01_exploration.ipynb` top to bottom. Every intermediate table and model score is saved to `data/`, so later steps can be rerun after a kernel restart with the setup cell before Step 7.
