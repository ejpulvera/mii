# Administrator guide

This guide is for administrators and the person who runs MII. It covers accounts, thresholds, exports and
model versions, then configuration, backups, monitoring and releases.

## Accounts

**The first administrator** is created on the server:

```
heroku run python -m mii.cli create-user --email a@clinic.example --name "A. Lim" --role administrator
```

The password is asked for at a hidden prompt.

**Everyone else** is added on **Administration → Users → Invite user**:

- MII shows a temporary password once. Give it to the person in person or by phone, never by e-mail.
- Roles are Radiologic technologist, Radiologist, Administrator and Model developer.
- A role change applies on the user's next click.
- **Deactivate** stops an account from signing in; **Reactivate** restores it. MII won't let you deactivate
  yourself or remove the last active administrator.
- **Unlock** clears a lockout after 5 wrong passwords. From the server, the same is
  `python -m mii.cli unlock-user --email ...`.

## Triage thresholds (two administrators)

The model sorts a breast into High when its probability is at least t_high, Low when it is below t_low,
and Intermediate otherwise. A case takes the higher of its two breasts' tiers. The thresholds ship with the
model bundle. They should be changed only after a local calibration study (NFR-12).

1. One administrator enters new values and a reason, then clicks **Propose**.
2. Nothing changes until a **different** administrator clicks **Approve**. Either can **Reject** it.
3. New thresholds apply to cases analysed **after** approval. Cases already analysed keep their tier.
4. Both administrators are recorded in the audit log.

While the thresholds equal the bundle's, MII also checks each tier against the one the inference service
computed.

## Exports

- **Export results CSV** is de-identified. Each case is a 16-character keyed hash, not its code. The file
  has the exam month instead of the date, plus the model's and the reader's tiers and BI-RADS. It has no
  patient codes and no free-text reasons. The hash key comes from `MII_FERNET_KEY`, so hashes stay the same
  between exports.
- **Export audit log** covers a date range: every sign-in, upload, view, decision, report, export and
  refused access, with user and time.
- Every export is itself written to the audit log.

## Model versions (model developer)

1. Load the new bundle into the inference service: set `MII_MODEL_VERSION` on the Container App, or
   `MII_BUNDLE_DIR` locally.
2. On **Model versions**, click **Validate and activate this bundle**. The service re-scores the bundle's
   golden cases, and every probability must match the notebooks within 0.0001. Only then does the
   version become active.
3. **Rollback:** point the Container App at the previous version (`az containerapp update ... --image ...:<tag>`
   or set `MII_MODEL_VERSION` back), then click **Activate (rollback)** next to that version.

## Configuration

Set these as Heroku config vars (web) or Container App secrets and variables (inference). Never put them in
the repository.

| Variable | Where | Purpose |
|---|---|---|
| `MII_ENVIRONMENT` | both | `production` turns on HSTS, Secure cookies and refuses missing secrets |
| `DATABASE_URL` / `MII_DATABASE_URL` | web | PostgreSQL (Heroku sets `DATABASE_URL`) |
| `MII_SESSION_SECRET` | web | signs the session cookie; 32+ random characters |
| `MII_FERNET_KEY` | web | encrypts every stored image, heat-map and report; also keys the export hashes |
| `MII_STORAGE_CONNECTION` | web, inference | Azure Blob connection string |
| `MII_INFERENCE_URL`, `MII_INFERENCE_SECRET` | web, inference | where the model runs, and the shared secret |
| `MII_SENTRY_DSN` | both | error reports (no request data, cookies, users or variables are sent) |
| `MII_MODEL_VERSION`, `MII_MODEL_CONTAINER` | inference | which bundle to download from Blob storage |
| `MII_IMAGE_URL_HOSTS` | inference | hosts `/v1/predict-url` may fetch from; empty turns it off |
| `MII_RUN_WORKER` | web | run the analysis worker in the web process (default on) |

Make the secrets with:

```
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

The first command makes `MII_SESSION_SECRET`; the second makes `MII_FERNET_KEY`.

!!! warning "Keep `MII_FERNET_KEY` safe"
    Lose it and every stored image and report is unreadable. Store a copy in a password manager that two
    people can open. Changing it needs every file re-encrypted, which MII doesn't do automatically.

Changing `MII_SESSION_SECRET` signs everyone out, which is the right step after a suspected leak.

## Backups and the restore drill (TC-30)

Heroku Postgres takes a daily logical backup once it is scheduled:

```
heroku pg:backups:schedule DATABASE_URL --at '02:00 Asia/Manila'
heroku pg:backups
```

Heroku doesn't notify you when a scheduled backup fails. Do the **restore drill** once a month, and before
every release:

```
heroku pg:backups:capture
heroku pg:backups:download
docker run -d --name mii-restore -e POSTGRES_USER=mii -e POSTGRES_PASSWORD=mii -p 55432:5432 postgres:16
sleep 5
docker exec -i mii-restore pg_restore --no-owner --no-acl -U mii -d mii < latest.dump
MII_DATABASE_URL=postgresql://mii:mii@localhost:55432/mii python -m mii.cli verify-db
docker rm -f mii-restore
rm latest.dump
```

`verify-db` must print `ok` on every line:

- every table is present;
- the schema is at the latest migration;
- every result points to a case and a model;
- at most one model version is active;
- the audit log still refuses changes.

It also prints the row counts; compare them with `heroku pg:info`. The dump contains pseudonymised
records, so delete it afterwards and never copy it to a shared drive. Images and reports live in Blob
storage. Turn on blob soft delete (14 days) in the storage account so a deleted file can be recovered.

## Monitoring and outages

- `health.yml` checks the web app and the inference service every 6 hours. If either fails it opens a
  GitHub issue labelled `critical`.
- Sentry reports errors from both services and, through its cron monitor, notices when the health check
  stops running.
- If the inference service is down, analyses retry 3 times (15 s apart), then show "Analysis failed" with
  **Try again**. Nothing is lost: the images stay stored. The first request after the service scales to
  zero can take up to about 2 minutes (cold start).

## Operations checklist (TC-32, NFR-11)

Monthly:

- [ ] Azure: a budget of $5 with alerts at 50%, 80% and 100% (Cost Management → Budgets). The Container App
      keeps min replicas at 0.
- [ ] Heroku: the Billing page shows charges covered by the student credit; the dyno is Basic and Postgres
      is Essential-0.
- [ ] Restore drill passed (above).
- [ ] Open `critical` issues: none.
- [ ] Dependabot pull requests reviewed.
- [ ] Note the month's cost in the project log. It must be $0 out of pocket.

## Releasing

1. Every pull request runs CI: quality, tests, end-to-end and accessibility, security, build.
2. Move the `[Unreleased]` notes in `CHANGELOG.md` under the new version, set `version` in
   `pyproject.toml`, and merge.
3. Tag the merge commit:

    ```
    git switch main
    git pull
    git tag -a v1.0.0 -m "MII 1.0.0"
    git push origin v1.0.0
    ```

4. The tag starts two workflows. `release.yml` publishes the GitHub Release from the changelog. `deploy.yml`
   builds the inference image, deploys both services and runs the production smoke tests:
   - the version is right;
   - the security headers and the Secure cookie are present;
   - the model is loaded.
