# The public list of hosted servers

Users of the app who host a server are found through this list. It also keeps
[which servers work with Netflix](#which-servers-work). It is a small program (a Worker) with a database
(D1) on Cloudflare, and fits in their free plan. It holds addresses only: no VPN traffic goes through it, because
guests connect to the hosts themselves.

## Before you set it up: Cloudflare's terms

[Section 2.2.1 (j)](https://www.cloudflare.com/terms/) of Cloudflare's agreement forbids, without their written
permission, to "use the Services to provide a virtual private network or other similar proxy services". This list
carries no traffic, but it is a part of such a service, and Cloudflare may see it that way and close the account. Ask
them before you publish it, and use an account that nothing else of yours depends on. If they say no, the same small
program can run elsewhere: the app only needs its address.

## Set it up

You need a free [Cloudflare account](https://dash.cloudflare.com/sign-up) and [Node.js](https://nodejs.org/) 22 or newer.
Confirm the account's email address first: Cloudflare refuses to publish anything before that.
In a terminal, in this folder:

1. Sign in. A browser window opens and asks you to allow it.

   ```
   npx wrangler@latest login
   ```

2. Make the database.

   ```
   npx wrangler@latest d1 create yabai-list
   ```

   If it asks whether to add it to the configuration, say no. Copy the `database_id` it prints into
   [wrangler.jsonc](wrangler.jsonc), in place of the one there.

3. Make its tables.

   ```
   npx wrangler@latest d1 execute yabai-list --remote --file=schema.sql
   ```

4. Publish the program. The first time, it asks you to choose a name for your `workers.dev` address. Everybody can see
   that name.

   ```
   npx wrangler@latest deploy
   ```

   It prints the list's address, such as `https://api.your-name.workers.dev`.

5. Open that address with `/v1/servers` at its end in a browser. `{"servers":[]}` means that it works.

6. Put the address, without `/v1/servers`, into `LIST_URL` in
   [immersionvpn/\_\_init\_\_.py](../immersionvpn/__init__.py), and build the app. To try it first from the source code:

   ```
   $env:YABAI_LIST = "https://api.your-name.workers.dev"; python -m immersionvpn
   ```

The database id and the address are not secret. Never put a Cloudflare API token into this repository.

## Look after it

Who hosts a server, and who is on the list, is your responsibility. Each command starts with
`npx wrangler@latest d1 execute yabai-list --remote --command`:

| To | Command |
| --- | --- |
| See who is online | `"SELECT id, ip, country, guests FROM servers"` |
| Remove a host for good | `"INSERT INTO blocked (who, reason) VALUES ('its id or address', 'why')"`, then `"DELETE FROM servers WHERE id = 'its id' OR ip = 'its address'"` |
| Let it in again | `"DELETE FROM blocked WHERE who = 'its id or address'"` |
| Close the list | `npx wrangler@latest delete` (without the start above). The app then says that the list does not answer |

A removed host disappears for everybody within a minute or so, but guests who are connected stay connected.

## How far the free plan goes

Cloudflare allows [100,000 requests](https://developers.cloudflare.com/workers/platform/limits/) and
[5 million rows read and 100,000 written](https://developers.cloudflare.com/d1/platform/pricing/) a day. Each host makes
144 requests a day, and each app one whenever it loads its servers. The first limit would be reached by, for example,
300 hosts and 55,000 loads a day. Beyond a limit the list does not answer until midnight UTC; nothing is charged.

## What it checks

- A host's address is where its request comes from. It cannot say another one.
- Before it is listed, and every ten minutes after that, the list calls the host back on its port. The answer needs a
  secret that only the host has. This check uses TCP, while guests use UDP, so a router that lets only TCP through
  goes unnoticed; the app's own tests then show the server as offline.
- One server for each address, and at most 12 changes a minute from one.
- A host that says nothing for 25 minutes is not shown, and is deleted within about two hours. Its secret is never stored.

It cannot check what a host does with its guests' traffic. The app says so to guests, too.

## Which servers work

`/v1/checks` holds what signed-in users of the app saw: the address of a server, and whether Netflix showed them
everything. Each user has one say about a server, their latest. Most decide, and if they are equal, the newest.

- "Works" counts for a day and "refused" for three. After that the entry is deleted.
- To count each user once, their address is stored only as a hash. The random number it was made with is deleted
  after a day, so the address cannot be found again.
- One request brings at most 40 servers, and one user at most 300. Only public IPv4 addresses are taken.
- Whether an answer is true cannot be checked here. Somebody can claim something false about a server; others who
  test it outvote them, and it is forgotten soon. `"DELETE FROM checks"` empties the list, and an entry in `blocked`
  with somebody's address keeps them out.

A list set up before these were added needs its new tables: repeat steps 3 and 4 above.

## Change it

`npx wrangler@latest d1 execute yabai-list --local --file=schema.sql` and then `npx wrangler@latest dev` run it on your own
computer, at `http://127.0.0.1:8787`. The other end is [directory.py](../immersionvpn/hosting/directory.py), which believes
nothing the list says without checking it.
