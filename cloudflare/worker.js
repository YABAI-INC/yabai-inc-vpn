// The public list of servers that users of YABAI INC. VPN host. See README.md for how to set it up.
//
// It holds addresses only. No VPN traffic comes here: guests connect to the hosts themselves.
//
//   GET    /v1/servers   everybody    the hosts that are online
//   PUT    /v1/servers   a host       "I am here", every ten minutes
//   DELETE /v1/servers   a host       "I am leaving"
//
// Nothing a host says about itself is believed if it can be found out: its address is where the
// request comes from, its country is Cloudflare's guess, and it is called back before it is listed.
import { connect } from "cloudflare:sockets";

const ONLINE = 25 * 60; // Seconds since a host was last heard of. It may miss one message.
const FORGET = 60 * 60;
const KEEP = 60; // The list is read from the database once a minute at most, in each place.
const MOST = 2000;

let remembered = { text: "", until: 0 };

const now = () => Math.floor(Date.now() / 1000);

function reply(status, data, more = {}) {
  const text = typeof data === "string" ? data : JSON.stringify(data);
  return new Response(text, {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      ...more,
    },
  });
}

const hex = (buffer) => [...new Uint8Array(buffer)].map((b) => b.toString(16).padStart(2, "0")).join("");

async function idOf(token) {
  return hex(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token)));
}

function whole(value, low, high) {
  return Number.isInteger(value) && value >= low && value <= high;
}

async function list(env) {
  if (remembered.until <= now()) {
    const { results } = await env.DB.prepare(
      "SELECT id, ip, port, key, country, guests, most, speed, ?1 - since AS up FROM servers " +
        "WHERE seen > ?2 ORDER BY seen DESC LIMIT ?3",
    ).bind(now(), now() - ONLINE, MOST).all();
    // Shortened, as the whole id is what an owner of the list blocks a host by.
    const servers = results.map((each) => ({ ...each, id: each.id.slice(0, 16) }));
    remembered = { text: JSON.stringify({ servers }), until: now() + KEEP };
  }
  return reply(200, remembered.text, { "Cache-Control": `public, max-age=${KEEP}` });
}

// Ask the host itself, at the address the request came from. It answers with something that
// only the holder of the token can know, so nobody can list a computer that is not theirs.
async function isThere(ip, port, token) {
  const question = hex(crypto.getRandomValues(new Uint8Array(16)));
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(token), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const wanted = hex(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`yabai-check:${question}`)));
  let socket, timer;
  const late = new Promise((_, refuse) => { timer = setTimeout(() => refuse(new Error("late")), 6000); });
  const talk = async () => {
    socket = connect({ hostname: ip, port });
    const writer = socket.writable.getWriter();
    await writer.write(new TextEncoder().encode(`YABAI1 ${question}\n`));
    const reader = socket.readable.getReader();
    let said = "";
    while (said.length < wanted.length) {
      const { value, done } = await reader.read();
      if (done) break;
      said += new TextDecoder().decode(value);
    }
    return said.trim() === wanted;
  };
  try {
    return await Promise.race([talk(), late]);
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
    try { socket?.close().catch(() => {}); } catch { /* It was never open. */ }
  }
}

async function change(request, env) {
  const ip = request.headers.get("CF-Connecting-IP") ?? "";
  if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(ip)) return reply(400, { error: "ipv4" });
  if (env.LIMIT && !(await env.LIMIT.limit({ key: ip })).success) return reply(429, { error: "slower" });
  const token = /^Bearer ([0-9a-f]{64})$/.exec(request.headers.get("Authorization") ?? "")?.[1];
  if (!token) return reply(401, { error: "token" });
  const id = await idOf(token);

  if (request.method === "DELETE") {
    await env.DB.prepare("DELETE FROM servers WHERE id = ?1").bind(id).run();
    return reply(200, {});
  }

  const text = await request.text();
  let said;
  try { said = JSON.parse(text.slice(0, 2000)); } catch { /* Refused below. */ }
  if (!said || typeof said !== "object" || !whole(said.port, 1, 65535) || !whole(said.guests, 0, 1000)
      || !whole(said.most, 1, 1000) || !whole(said.speed, 1, 10000)
      || typeof said.key !== "string" || !/^[A-Za-z0-9+/]{43}=$/.test(said.key)) {
    return reply(400, { error: "invalid" });
  }
  if (await env.DB.prepare("SELECT who FROM blocked WHERE who IN (?1, ?2)").bind(ip, id).first()) {
    return reply(403, { error: "blocked" });
  }
  if (!(await isThere(ip, said.port, token))) return reply(422, { error: "unreachable" });

  const country = /^[A-Z]{2}$/.test(request.cf?.country ?? "") ? request.cf.country : "XX";
  const time = now();
  const update = await env.DB.prepare(
    "UPDATE servers SET port = ?3, key = ?4, country = ?5, guests = ?6, most = ?7, speed = ?8, seen = ?9 " +
      "WHERE id = ?1 AND ip = ?2",
  ).bind(id, ip, said.port, said.key, country, said.guests, said.most, said.speed, time).run();
  if (!update.meta.changes) {
    const other = await env.DB.prepare("SELECT id, seen FROM servers WHERE ip = ?1").bind(ip).first();
    if (other && other.id !== id && other.seen > time - ONLINE) return reply(409, { error: "taken" });
    await env.DB.batch([
      env.DB.prepare("DELETE FROM servers WHERE id = ?1 OR ip = ?2").bind(id, ip),
      env.DB.prepare(
        "INSERT INTO servers (id, ip, port, key, country, guests, most, speed, since, seen) " +
          "VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?9)",
      ).bind(id, ip, said.port, said.key, country, said.guests, said.most, said.speed, time),
    ]);
  }
  return reply(200, { ip, country });
}

export default {
  async fetch(request, env) {
    try {
      if (new URL(request.url).pathname !== "/v1/servers") return reply(404, { error: "not found" });
      if (request.method === "GET") return await list(env);
      if (request.method === "PUT" || request.method === "DELETE") return await change(request, env);
      return reply(405, { error: "method" });
    } catch (error) {
      console.error(error);
      return reply(503, { error: "busy" });
    }
  },

  async scheduled(_event, env) {
    await env.DB.prepare("DELETE FROM servers WHERE seen < ?1").bind(now() - FORGET).run();
  },
};
