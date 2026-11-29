# UI development

For contributors and AI assistants: keep UI changes in `frontend/`. No backend,
database, environment file, or Google account is needed.

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Run `npm test` to check changes.

- `src/mockRoutes.js` simulates the API; `src/mockData.js` holds a public club
  and event snapshot. Event dates and Instagram image URLs can become stale.
- Preview sign-in and saved events are local to the browser. They do not use
  real accounts or change real data.
- `npm run dev:api` and production builds use the real API instead.
