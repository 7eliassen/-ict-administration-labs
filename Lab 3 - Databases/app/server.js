const express = require('express');
const { Pool } = require('pg');

const PORT = Number(process.env.PORT || 3000);
const PRIMARY_URL =
  process.env.PRIMARY_URL || 'postgres://admin:password123@localhost:5434/app';
const REPLICA_URL =
  process.env.REPLICA_URL || 'postgres://admin:password123@localhost:5433/app';

const primary = new Pool({ connectionString: PRIMARY_URL, max: 5 });
const replica = new Pool({ connectionString: REPLICA_URL, max: 5 });

primary.on('error', (err) => console.error('[primary]', err.message));
replica.on('error', (err) => console.error('[replica]', err.message));

const app = express();
app.use(express.json());
app.use(express.static('public'));

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Таблицу создаём на primary; на реплику она приедет обычным WAL.
async function ensureSchema() {
  for (let attempt = 1; ; attempt++) {
    try {
      await primary.query(`
        CREATE TABLE IF NOT EXISTS notes (
          id bigserial PRIMARY KEY,
          body text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        )
      `);
      console.log('schema ready on primary');
      return;
    } catch (err) {
      console.error(`primary not ready (attempt ${attempt}): ${err.message}`);
      await sleep(2000);
    }
  }
}

// Создать одну запись — всегда в primary.
app.post('/api/notes', async (req, res) => {
  try {
    const body = String(req.body?.body || `Запись ${new Date().toISOString()}`).slice(0, 500);
    const { rows } = await primary.query(
      'INSERT INTO notes (body) VALUES ($1) RETURNING id, body, created_at',
      [body]
    );
    res.json({ ok: true, note: rows[0] });
  } catch (err) {
    res.status(500).json({ ok: false, error: err.message });
  }
});

// Одна и та же выборка, но с разных серверов: primary и replica.
function makeNotesHandler(pool, source) {
  return async (req, res) => {
    try {
      const { rows } = await pool.query(
        'SELECT id, body, created_at FROM notes ORDER BY id DESC LIMIT 50'
      );
      res.json({ ok: true, source, notes: rows });
    } catch (err) {
      res.status(500).json({ ok: false, source, error: err.message });
    }
  };
}

app.get('/api/notes/primary', makeNotesHandler(primary, 'primary'));
app.get('/api/notes/replica', makeNotesHandler(replica, 'replica'));

// Пачка записей — в primary, чтобы поймать лаг реплики.
// Количество задаётся через ?count=N или JSON { "count": N }.
// Пишем батчами: каждая порция — отдельный коммит, поэтому реплика
// успевает применять WAL постепенно, пока нагрузка ещё идёт.
const LOAD_BATCH_SIZE = 10000;

app.post('/api/load', async (req, res) => {
  try {
    const requested = Number(req.body?.count ?? req.query.count);
    const count = Math.min(
      Math.max(Number.isFinite(requested) && requested > 0 ? Math.floor(requested) : 5000, 1),
      500000
    );

    let inserted = 0;
    for (let offset = 0; offset < count; offset += LOAD_BATCH_SIZE) {
      const batch = Math.min(LOAD_BATCH_SIZE, count - offset);
      const { rowCount } = await primary.query(
        `INSERT INTO notes (body)
         SELECT 'Нагрузка #' || g
         FROM generate_series($1::bigint, $2::bigint) AS g`,
        [offset + 1, offset + batch]
      );
      inserted += rowCount;
    }

    res.json({ ok: true, inserted });
  } catch (err) {
    res.status(500).json({ ok: false, error: err.message });
  }
});

ensureSchema();

app.listen(PORT, () => {
  console.log(`notes service listening on http://localhost:${PORT}`);
  console.log(`primary: ${PRIMARY_URL.replace(/:[^:@/]+@/, ':***@')}`);
  console.log(`replica: ${REPLICA_URL.replace(/:[^:@/]+@/, ':***@')}`);
});
