# Phase 1 workspace setup

The existing public map and calculators remain public. The finale demonstration uses
`AUTH_MODE=demo` on the backend and `VITE_AUTH_MODE=demo` in the frontend. The login
page accepts `planner@demo.gov.in` / `demo123` and creates or reuses one SQL officer
row with UID `demo-officer-01`. Projects remain in the existing relational database.
This is prototype access, not verified government identity or confidential storage.
All visitors with the demo credentials share the same demo officer and projects.

For a future Firebase deployment, switch both mode variables to `firebase`, configure
the Firebase values below, and provision approved officers. Project and workspace
routes continue to use the same backend APIs.

## Configuration

Frontend build variables (Firebase client configuration, not service credentials):

- `VITE_AUTH_MODE` (`demo` or `firebase`)
- `VITE_FIREBASE_API_KEY`
- `VITE_FIREBASE_AUTH_DOMAIN`
- `VITE_FIREBASE_PROJECT_ID`
- `VITE_FIREBASE_APP_ID`
- `VITE_API_BASE_URL` when frontend and backend have different origins

Backend variables:

- `AUTH_MODE` (`demo` or `firebase`)
- `FIREBASE_SERVICE_ACCOUNT_JSON` as a backend secret, or
  `GOOGLE_APPLICATION_CREDENTIALS` for application default credentials supplied
  by the hosting platform
- `DATABASE_URL` for a durable relational database; omitted locally for SQLite
- `ALLOWED_ORIGINS` with comma-separated exact frontend origins in production

For Firebase mode, enable Google sign-in in the Firebase Authentication console and authorize the
deployed frontend domain. Email/password sign-in is shown for existing Firebase
accounts only; public account creation does not grant workspace approval. Keep
Firebase Admin credentials on the backend host and out of source control.

`render.yaml` now requires `ALLOWED_ORIGINS` to be supplied for cross-origin frontend
requests. Include the URL scheme, for example an HTTPS origin. The default CORS
policy allows localhost development origins only. CORS does not authorize private APIs.

## Database and first administrator

The backend runs the additive `2026_12_phase1_private_workspace` migration at
startup. To run it manually from `backend/`:

```text
python -m migrations.phase1_private_workspace
```

It creates `schema_migrations`, `officers`, `projects`, `project_members`, and
`audit_events`. It does not drop or reseed charger and analytical tables.

For Firebase mode, after a trusted administrator signs in and verifies their email, a
host operator with database and Firebase Admin credentials runs, from `backend/`:

```text
python -m scripts.bootstrap_admin <firebase-uid>
```

The script looks up that UID in Firebase, checks an active verified account, and
approves the corresponding SQL officer row as administrator. There is no public
administrator creation endpoint. Other users first sign in to create a pending
SQL officer row; the administrator then approves them at `/admin`.

Project membership grants viewing by default. An administrator may use the API
to grant `editor` access. Administrators do not automatically gain read access
to project contents. Project changes require the latest revision number.

## Production limitation

The checked-in SQLite database is suitable for local demonstration, not
confidential production storage on an ephemeral filesystem. Deploy a durable,
backed-up relational database through `DATABASE_URL`, verify access controls and
retention, and run migration before accepting private data. No government
certification or verified government identity is implied by Firebase sign-in.
