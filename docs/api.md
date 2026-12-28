# Egg case identification API

Send a link to a photo. Get back each shark or skate egg case in it, with a species and a
confidence. `openapi.yaml` is the same contract in machine-readable form.

| | |
|---|---|
| Endpoint | `POST https://james-hirst-1998--eggic-api.modal.run/v1/identify` |
| Authentication | your key in the `X-API-Key` header |
| Format | JSON in, JSON out |

Keep the key on a server or in a database secret, never in an app or a web page.

## Request

```json
{
  "file_id": 12345,
  "sighting_id": "125117",
  "image_url": "https://.../sign/...?token=...",
  "callback_url": "https://.../egg-case-result"
}
```

| field | | |
|---|---|---|
| `file_id` | required | string or whole number, returned exactly as sent |
| `sighting_id` | required | string or whole number, returned exactly as sent |
| `image_url` | required | an https link to one JPEG, PNG or WebP of at most 30 MB. Redirects are not followed. It is fetched as soon as the request arrives, so a signed link only needs to last a few minutes |
| `callback_url` | recommended | an https endpoint of yours that the answer is posted to. Leave it out only for testing |

One photo per request. Photos are not stored.

## Getting the answer

The model takes 5 to 25 seconds a photo, and it sleeps when it is not in use, so the first photo
after a quiet spell takes about a minute, occasionally longer. That is too long to hold a
database request open, so send a `callback_url` with every photo:

1. You send the photo. The API checks the key, fetches the photo and replies `202` within a few
   seconds:

   ```json
   {"file_id": 12345, "sighting_id": "125117", "outcome": "accepted"}
   ```

2. When the answer is ready, it is posted to your `callback_url` as JSON, with the same key in
   the `X-API-Key` header so you can check it came from here.
3. You save it and reply with any 2xx status. Anything else is retried up to three more times
   over about three minutes, so the same answer can arrive twice: upsert on `file_id`.

If the model fails, the callback has an `error` in place of the answer.

**For testing**, leave `callback_url` out. The connection stays open and the answer is the reply,
which is the quickest way to try a photo from the command line. Set your timeout to at least 150
seconds. If the model is slow to start you get a `504`.

## The answer

```json
{
  "file_id": 12345,
  "sighting_id": "125117",
  "outcome": "ok",
  "advice": null,
  "count": 2,
  "species": [
    {"species": "Nursehound", "name": "Nursehound", "latin": "Scyliorhinus stellaris", "count": 1, "confidence": 0.6342, "confident": false},
    {"species": "BlondeRay", "name": "Blonde Ray", "latin": "Raja brachyura", "count": 1, "confidence": 0.9635, "confident": true}
  ],
  "cases": [
    {
      "n": 1,
      "species": "Nursehound",
      "name": "Nursehound",
      "latin": "Scyliorhinus stellaris",
      "confidence": 0.6342,
      "confident": false,
      "box": [0.1748, 0.0, 0.3311, 0.6745],
      "outline": [[[0.3027, 0.0], [0.2783, 0.0143], [0.2715, 0.0117]]],
      "scores": {"Nursehound": 0.6342, "BlondeRay": 0.2515, "RareSpecies": 0.0349}
    },
    {
      "n": 2,
      "species": "BlondeRay",
      "name": "Blonde Ray",
      "latin": "Raja brachyura",
      "confidence": 0.9635,
      "confident": true,
      "box": [0.3057, 0.069, 0.5918, 0.9961],
      "outline": [[[0.3145, 0.112], [0.3057, 0.1276], [0.3066, 0.1667]]],
      "scores": {"BlondeRay": 0.9635, "Nursehound": 0.0074, "RareSpecies": 0.0045}
    }
  ],
  "model": {"version": "1.0", "threshold": 0.95}
}
```

(`outline` and `scores` are shortened here.)

| field | meaning |
|---|---|
| `outcome` | what happened, see below. Read this first |
| `advice` | a sentence you can show the user. Null when `outcome` is `ok` |
| `count` | egg cases in the photo. Null when it could not be counted |
| `species` | one entry per species found: how many, the lowest `confidence` among them, and `confident`, which is true only when every one of them is |
| `cases` | one entry per egg case, from the top of the photo down |
| `cases[].species` | species key, see below |
| `cases[].confidence` | 0 to 1 |
| `cases[].confident` | true when the answer can be relied on. When false, treat the species as a best guess |
| `cases[].box` | `[x0, y0, x1, y1]` as fractions of the photo's width and height, with the photo the right way up. Null when the species was read from the whole photo |
| `cases[].outline` | the edge of the egg case, as polygons of `[x, y]` points in the same fractions, or null |
| `cases[].scores` | the confidence for every species key |
| `model` | the model version (see below), and the confidence at which a case counts as confident |

### Model versions

`model.version` goes up whenever the model is improved. Nothing in your code needs to change:
the address, the fields and the species keys stay the same, though the same photo may get a
different answer. Treat it as text.

### Outcomes

These are all normal answers (`200`), not errors.

| `outcome` | meaning | `count` | `cases` |
|---|---|---|---|
| `ok` | the egg cases were found and each was given a species. Check `confident` on each | a number | one per egg case |
| `unsure` | it could not tell how many egg cases there are, or whether there is one. Needs a person | null | one best guess, never confident |
| `too_many` | more than 8 egg cases. None is named | null | empty |
| `no_egg_case` | no egg case in the photo | 0 | empty |

For `unsure` and `too_many`, `advice` asks for a better photo: "Lay them flat, not touching, 8
or fewer per photo."

### Species keys

| key | name | latin |
|---|---|---|
| `BlondeRay` | Blonde Ray | Raja brachyura |
| `CuckooRay` | Cuckoo Ray | Leucoraja naevus |
| `FlapperSkate` | Flapper Skate | Dipturus intermedius |
| `Nursehound` | Nursehound | Scyliorhinus stellaris |
| `SmallEyedRay` | Small-eyed Ray | Raja microocellata |
| `SmallSpottedCatshark` | Small-spotted Catshark | Scyliorhinus canicula |
| `SpottedRay` | Spotted Ray | Raja montagui |
| `ThornbackRay` | Thornback Ray | Raja clavata |
| `UndulateRay` | Undulate Ray | Raja undulata |
| `RareSpecies` | Rare species | Starry, Blue or White Skate, or Blackmouth Catshark. Send to an expert |
| `NoEggCase` | Not an egg case | only appears as a best guess, never confident |

## Storing the answer

Keep the whole JSON as it arrives, in a `jsonb` column with one row per `file_id`, and copy out
the fields you want to show or search, such as `outcome`, `count`, `species` and
`model.version`. The raw copy means nothing is lost if you want another field later, and the
version tells you which model gave each answer. Keep these apart from the confirmed
identifications, so the two can be compared.

## What the confidence means

A case is `confident` at 0.95 or above. On 224 test photos the model was confident on 190 (85%)
and had the right species on all of them. The 0.95 line was chosen using those same photos, so
expect an occasional confident mistake on new ones. Below the line, the species is a best guess
for a person to check.

The confidence is about the species, not the count. The count can be wrong, mostly when egg
cases touch, overlap or are partly hidden.

## Errors

Every error has the same shape. `code` will not change; `message` might.

```json
{"file_id": 12345, "sighting_id": "125117", "error": {"code": "image_unavailable", "message": "The image link answered 400. It may have expired."}}
```

| status | `code` | why | what to do |
|---|---|---|---|
| 400 | `invalid_request` | the body is not JSON, or a field is missing or wrong | fix the request |
| 401 | `unauthorized` | missing or wrong `X-API-Key`. No ids in the reply | check the key |
| 404, 405 | `not_found`, `method_not_allowed` | wrong path, or not a POST. No ids in the reply | use `POST /v1/identify` |
| 413 | `image_too_large` | over 30 MB, or too many pixels | send a smaller photo |
| 415 | `unsupported_image` | not a readable JPEG, PNG or WebP (HEIC is not accepted) | convert it |
| 422 | `image_unavailable` | the link did not work, often because it expired | send a fresh link |
| 500 | `internal_error` | something failed here | try again |
| 504 | `timeout` | the model took too long to start | try again, or use `callback_url` |

With a `callback_url`, every error except the last two comes back straight away.

## Examples

The first three wait for the answer, which is handy for testing. The last one, for Supabase, uses
`callback_url` and is the one to build on.

**curl**

```bash
curl -X POST https://james-hirst-1998--eggic-api.modal.run/v1/identify \
  -H "X-API-Key: $EGG_CASE_API_KEY" -H "Content-Type: application/json" \
  -d '{"file_id": 12345, "sighting_id": "125117", "image_url": "https://example.com/photo.jpg"}'
```

**Python**

```python
import os, requests

r = requests.post(
    "https://james-hirst-1998--eggic-api.modal.run/v1/identify",
    headers={"X-API-Key": os.environ["EGG_CASE_API_KEY"]},
    json={"file_id": 12345, "sighting_id": "125117", "image_url": "https://example.com/photo.jpg"},
    timeout=150,
)
answer = r.json()
if not r.ok:
    raise RuntimeError(answer["error"]["message"])
print(answer["outcome"], answer["species"])
```

**JavaScript**

```js
const res = await fetch("https://james-hirst-1998--eggic-api.modal.run/v1/identify", {
  method: "POST",
  headers: { "X-API-Key": process.env.EGG_CASE_API_KEY, "Content-Type": "application/json" },
  body: JSON.stringify({ file_id: 12345, sighting_id: "125117", image_url: "https://example.com/photo.jpg" }),
});
const answer = await res.json();
if (!res.ok) throw new Error(answer.error.message);
console.log(answer.outcome, answer.species);
```

**Supabase `pg_net`**

Store the key once in Supabase Vault, so it is never written into a trigger or a migration:

```sql
select vault.create_secret('<your key>', 'egg_case_api_key');
```

Then send each photo:

```sql
select net.http_post(
  url := 'https://james-hirst-1998--eggic-api.modal.run/v1/identify',
  headers := jsonb_build_object(
    'Content-Type', 'application/json',
    'X-API-Key', (select decrypted_secret from vault.decrypted_secrets where name = 'egg_case_api_key')),
  body := jsonb_build_object(
    'file_id', 12345,
    'sighting_id', '125117',
    'image_url', '<signed link>',
    'callback_url', '<your endpoint>'),
  timeout_milliseconds := 30000
);
```

In a trigger, make the function `security definer`, or the roles that insert rows cannot read
Vault. Set `timeout_milliseconds`: `pg_net` gives up after 2 seconds by default, and the `202` can take
longer than that. Errors sent straight away land in `net._http_response`, not at your callback. If
`callback_url` is a Supabase Edge Function, turn off its JWT check and check `X-API-Key` instead.
