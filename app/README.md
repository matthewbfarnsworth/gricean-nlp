# app

The study site as hosted at https://matthewfarnsworth.dev/labs/gricean-nlp/. Runs on a single CloudFlare worker. `public/` is the page, `src/` is the server, and the data goes in a D1 database called `gricean-nlp`. Cards and prompts come from `../study/` and get bundled in on deploy.

## Run it locally

```
npm install
npx wrangler d1 migrations apply gricean-nlp --local
npx wrangler dev
```

Open at http://localhost:8787/labs/gricean-nlp/ and add `?reset` to the URL to start over as a new participant.

Set the LLM API key at `.dev.vars` as `LLM_API_KEY="..."`.

## Deploy

```
npx wrangler secret put LLM_API_KEY
npx wrangler deploy
```

When there is a new migration in `migrations/`, apply it before deploying with 

```npx wrangler d1 migrations apply gricean-nlp --remote```

Model settings are under `vars` in `wrangler.jsonc`.

## Data

Tables are in `migrations/0001_init.sql`. To export the data and run the analysis, see [`../analysis/README.md`](../analysis/README.md). Before sending the link out, clear the test sessions:

```
npx wrangler d1 execute gricean-nlp --remote --command "DELETE FROM judge_calls; DELETE FROM candidates; DELETE FROM ratings; DELETE FROM messages; DELETE FROM conversations; DELETE FROM sessions;"
```