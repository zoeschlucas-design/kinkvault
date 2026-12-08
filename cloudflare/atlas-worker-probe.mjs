import { MongoClient } from 'mongodb';

export async function checkAtlasFromWorker(env) {
  if (!env.MONGO_URL || !env.DB_NAME) return 'missing-config';
  let client;
  try {
    client = new MongoClient(env.MONGO_URL, {
      maxPoolSize: 1,
      serverSelectionTimeoutMS: 5000,
      connectTimeoutMS: 3000,
      timeoutMS: 7000,
    });
    const database = client.db(env.DB_NAME);
    await database.command({ ping: 1 });
    for (const name of ['users', 'media']) {
      const document = await database.collection(name).findOne({}, { projection: { _id: 1 } });
      if (!document) return 'missing-data';
    }
    return 'ready';
  } catch (error) {
    if ([13, 18, 8000].includes(error?.code)) return 'auth-failed';
    if (error?.name === 'MongoParseError') return 'invalid-config';
    if (['ENOTFOUND', 'ENODATA', 'EAI_AGAIN'].includes(error?.code)) return 'dns-error';
    if (error?.name === 'MongoServerSelectionError') return 'server-selection-timeout';
    return 'connection-or-driver-error';
  } finally {
    if (client) await client.close().catch(() => {});
  }
}
