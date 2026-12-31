# How a phone talks to Bridge, version 1

Bridge can be read and used from a phone. The phone never reaches Bridge
itself. A **service in front** does: it runs on the same computer, admits the
phone, and passes messages on. Bridge checks everything that acts once more.

This page and the examples in `tests/fixtures/phone/` are the contract.
Whoever changes one changes the other, and the tests of both sides.

## The door

**There is one only if the key file exists:** `/etc/bridge/phone-keys` on
Linux, `C:\ProgramData\Bridge\phone-keys` on Windows. One public key a line,
in OpenSSH's form (`ecdsa-sha2-nistp256 AAAA… comment`), P-256 only. Bridge
does not use the file if its own user could write to it or to the folder it
is in, and says so in its log. `bridge --fake --phone-keys FILE` takes another
file, for tests, whoever may write it, and is refused without `--fake`.

**`phone.json`** in Bridge's data folder, written at the start, readable by its
user only, gone when Bridge has closed:

```json
{"version":1,"port":40123,"key":"<43 letters>","run":"<32 hexadecimal digits>","pid":4711}
```

- `run` is new at every start of Bridge. It names this computer and this start.
- `key` lets the holder read, and clear a "not seen" mark, and nothing else. The
  service connects to `127.0.0.1:<port>` and sends `{"key":"…"}` as its first
  line, within 5 seconds. Without it, or with a wrong one, Bridge closes the
  connection and says nothing.
- One service at a time: a new connection with the key takes the place of the
  one before. Bridge first stops reading from the old one, and what it had not
  read there is gone.
- Bridge reads one line after another. The line of an act is finished when the
  act is taken or refused, before the next line is read. So `not_here`, as the
  answer to `outcome`, is final for every act that was sent before the question
  on this connection or on an older one.

**Lines.** Each message is a JSON object on a line of its own, UTF-8, ended by
`\n`: at most 1 MiB to Bridge, 4 MiB from it. A longer line closes the
connection. Unknown fields are ignored on both sides. Times are whole seconds since
1970, UTC. A field that is not known is `null`, never 0 or "". No text holds a lone
surrogate: Bridge puts U+FFFD in its place before it counts, hashes or sends.

| | |
|---|---|
| Request | `{"id":7,"op":"chat","args":{…}}` |
| Answer | `{"id":7,"ok":true,"result":{…}}` or `{"id":7,"ok":false,"error":{"code":"…","words":"…"}}` |
| Push | `{"push":"list",…}` |

`words` is a sentence to show. Codes: `bad_request`, `unknown_op`, `too_big`,
`not_here`, `bad_signature`, `other_run`, `used_before`, `internal`.

## Reading

| `op` | `args` | `result` |
|---|---|---|
| `hello` | | `{"version":1,"run","bridge":"<short commit>","can":[<ops and acts>],"alive_every":15}` |
| `list` | | `{"count","folders":[Folder],"chats":[Chat]}`, then `list` pushes |
| `tools` | | `{"tools":[Tool],"new_chat":{"<folder id>":{"tool","model","effort"}},"default_tool":"<id>"}` |
| `chat` | `chat` | `{"chat","count","items":[Item],"older":"<mark>"\|null,"cards":[Card],"queued":Queued\|null}`, then `chat` pushes |
| `older` | `chat`, `before` | `{"items":[Item],"older"}` |
| `leave` | `chat` | `{}` |
| `detail` | `chat`, `item`, `which`: `input`, `output` or `text` | `{"text","cut":false}`, up to 1 MiB; `cut`: the rest is at the computer |
| `usage` | `since`: `today`, `7d` or `30d` | Usage, this computer's own share only |
| `outcome` | `action_id` | Outcome, or `{"state":"not_here"}` |
| `seen` | `chat`, `turn` | `{"cleared":true\|false}`: clears the mark if that is still the last finished turn |

**Pushes.** `list`: `{"push":"list","after":41,"count":42,"chats":[Chat],"gone":["<id>"]}`,
with `folders` when they changed. `chat`:
`{"push":"chat","chat","after":17,"count":18,"items":[Item],"grow":[{"id","at":120,"add":"…"}]}`,
with `cards` (all open ones) and `queued` when they changed. `tools`: ask again.
`outcome` and `notice`: below. `closing`: `{"push":"closing","why":"quit"}`, or
`restart`. `again`: `{"push":"again","what":"list"}` or `"chat"` with `chat`: this
viewer was too slow, and has to read it anew.

**Items in a push.** An item in `items` takes the place of the one with its `id`; if
there is none, it goes to the end. `items` come before `grow`, and an item is never in
both. An answer with a `count` holds everything up to it, and the first push after it
follows that count.

An item that a phone does not hold, and whose `at` is not after that of the oldest item
it holds, is left out while there are older pages to ask for. It comes with `older`. A
`grow` for an item that is not held is passed over while there are older pages to ask for.

**Counting.** `count` is the number of the last change to the list or the chat, not
the number of chats or items. `after` is the count that a push follows. A reader that
holds another one reads the whole again. `grow` adds to the text of an item at `at`,
counted in Unicode code points; if the text held is not that long, read again.
`alive`, every 15 seconds: `{"push":"alive","run","list":42,"chats":{"<id>":18}}`.
Counts that do not fit mean a push was lost.

### The shapes

- **Folder**: `{"id","name","under":"dev"|null,"saved":true}`. `id` is the first
  16 hexadecimal digits of the SHA-256 of the folder's normalised path. `under`
  is the name of the folder above, given when two have one name. Never a path.
  `saved: false`: chats are there, and none can be started.
- **Chat**: `{"id","folder","title","tool","model":Choice|null,"effort":Choice|null,"mode":Choice|null,"ask_more":true|false|null,"state","says":"…"|null,"since":ts|null,"last":ts,"unseen":"<turn>"|null,"incarnation":3,"cost":"$4.10 of plan use"|null,"branch":"main"|null,"cards":["<card id>"],"helpers":[{"chat","tool","model":Choice|null,"state","says"}],"notify":{"waiting":false,"finished":false},"more":[…]}`.
  `state`: `starting`, `working`, `waiting`, `idle`, `stopped`, `failed`. `says`: what it is doing, or
  why it failed. `more`: facts with a label for a chat's menu, each `{"label","text"}`.
  Helpers are not in the list.
- **Choice**: `{"value","label"}`.
- **Tool**: `{"id","name","short","mark":"claude"|null,"costs":{"kind","words"},"ready":{"state","says"},"can":{"deny_note","pictures","files","queue"},"options":[Option],"ask_more":{"off":{"mode":"auto"},"on":{"mode":"default"}}|null}`.
  `costs.kind`: `plan`, `allowance`, `dollars`, `nothing`, `unknown`. `ready.state`:
  `ready`, `busy`, `loading`, `signed_out`, `missing`, `unknown`.
- **Option**: `{"name","label","value","midchat":true,"choices":[{"value","label","note"}],"by_model":{"<model>":[…]}|null}`.
  `value` is what a new chat gets. `note` is a sentence or `null`.
- **Item**: `{"id","at","turn":"…"|null,"kind",…}`, and by `kind`:
  - `mine`: `parts`: [Part], `cut`, `from`: `you`, `report`, `agent` or `offer`;
  - `text`, `thinking`: `text`, `cut`, `done`;
  - `tool`: `name`, `title`, `shape` (`read`, `edit`, `command`, `search`, `other`),
    `state` (`running`, `done`, `failed`, `denied`), `input` and `output`, each
    `{"text","cut","lines"}` or `null`, `changes`: `{"added","removed"}` or `null`;
  - `card`: `card`, `title`, `outcome` (`open`, `allowed`, `denied`, `answered`,
    `approved`, `sent_back`, `lost`), `by` (`you`, `auto`) or `null`, `note`;
  - `notice`: `text`, `tone` (`plain`, `error`).

  An item of another kind has `text`, and is shown as that.
- **Part**: `{"kind":"text","text"}`. To come: `picture` and `file`, with `name`,
  `bytes`, `number` and `sha256`. In what Bridge sends they already stand, with
  `name` and `bytes`. Sent to a Bridge that does not take them, they are refused.
- **Queued**: `{"number":2,"parts":[Part]}`. `number` rises whenever what waits is
  another message, or none.
- **Usage**: `{"at","totals":Row,"tools":[Row],"models":[Row],"folders":[Row],"plans":[{"tool","name","at","windows":[{"name":"5 h","seconds":18000,"used":41.0,"resets":ts}]}]}`.
  **Row**: `{"key","label","turns","input","output","cached","thinking","dollars","plan","unknown"}`.
  `dollars` is money really paid. `plan` is dollars too, at list price: what the turns that
  a plan covered would have cost. `unknown` counts the turns whose cost nobody knows. They
  are in `turns` too.

### A page of a chat

The last 80 items or 256 KB, whichever is less, and at least one. `older` takes
the mark it was given. A tool's `input` and `output` are cut at 4 KB each, with
`cut` and the number of `lines` of the whole. The text of any other item is cut at
256 KB and then no longer grows. A text that grows is sent at most four times a
second.

## A card

`{"id","chat","incarnation","text":"<the card>"|null,"hash":"<64 hexadecimal digits>"|null,"answer_by"}`

`text` is a JSON object written by Bridge once and never written anew. `hash` is
the SHA-256 of its UTF-8 bytes. A card of more than 256 KB has `null` for both, and is
answered at the computer.

```json
{"card":1,"id":"req-1","kind":"permission","tool":"OpenCode","title":"Shell",
 "reasons":["Network access to example.org"],
 "fields":[{"label":"command","text":"make check","style":"code"}],"questions":[],"plan":null,
 "answers":["allow","deny"],"deny_note":true}
```

It has these eleven keys, always all of them, and no others:

| Key | What it holds |
|---|---|
| `card` | 1, the version of this table |
| `id`, `tool`, `title` | The request's id; the tool's name; what it is about |
| `kind` | `permission`, `question` or `plan` |
| `reasons` | [text]: why the tool asks |
| `fields` | `[{"label","text","style"}]`, `style`: `code`, `text` or `change` (a unified diff) |
| `questions` | `[{"id","text","header":"…"\|null,"many":false,"own_words":true,"choices":[{"label","note":"…"\|null}]}]` |
| `plan` | The plan's text, Markdown, for `kind: plan`; else `null` |
| `answers` | `["allow","deny"]`, `["answers"]` or `["approve","send_back"]` |
| `deny_note` | Whether a refusal may carry a note |

Every value the tool gave is in it. What Bridge has no name for is a field of its
own with the label `more`, `style: code`, and `<name>: <value as JSON>` as its text.

**This is the one place where something unknown is not passed over.** A phone
shows all of a card. It offers no answer if the hash does not fit, if `card` is not
1, if there is a key, a `kind`, a `style` or an answer it does not know, if one is
missing, or if it cannot show a part of it.

`answer_by`: `request` and `bridge` close with an answer. `message`: the tool takes a
message for one; an answer works too, and Bridge makes the message. Whoever answers,
at the computer or from the phone, claims the card by `id` and `hash` first, and only
the first gets it.

## Acting

`{"id":8,"op":"act","args":{"signed":"<text>","sig":"<base64>"}}`

`signed` is a JSON object that the phone wrote. `sig` is the DER form of an ECDSA
P-256 SHA-256 signature over its exact UTF-8 bytes, by a key in the key file.
Bridge reads `op`, which has to be `bridge`, `action_id` (a lower-case UUID) and `args`
from it. What else stands there is the service's. `args` has `run`, `act` and the
fields of that act. **Every act but `start` has `chat` and `incarnation`,** and is
`stale` if the chat has been started anew since.

| `act` | Fields | Outcome's `result` |
|---|---|---|
| `start` | `folder`, `tool`, `options`: `{"model","effort","mode"}` as far as the tool has them, `ask_more`: `true`, `false` or `null`, `notify`, `title` or `null`, `parts` | `{"chat"}` |
| `send` | `parts`, `cards`: `[{"id","hash"}]`, the cards with `answer_by: message` that were open when it was written, `[]` for none | `{"queued":true\|false}` |
| `answer` | `card`, `hash`, `answer` | `{"outcome"}` |
| `interrupt`, `stop` | | `{}` |
| `set` | `name`: `model`, `effort`, `mode` or `ask_more`, `from`, `to` | `{"value"}`, read back |
| `notify` | `from`, `to`: `{"waiting","finished"}` | `{}` |
| `queued` | `number`, `do`: `send`, `discard` or `replace`, with `parts` and `cards` for `replace` | `{}` |
| `rename` | `title` | `{"title"}` |

- `start` with `ask_more` other than `null` puts all the settings of the tool's `on`
  or `off` in place before the first message goes out. With `true`, a `mode` other
  than the one in `off` or `on` does not fit.
- `start` may have `parts: []`. Then the chat is made with its settings, switches and
  title, no message is sent, and the result is `{"chat"}` all the same. `send`, and
  `queued` with `replace`, refuse an empty message with `does_not_fit`.
- `send` never replaces a message that waits: it is refused with `queue_changed`,
  and `queued` with `replace` is how to do that.
- `queued` with `send` ends the turn, and what waits then goes out, as at the
  computer.

`answer` is `{"kind":"allow"}`, `{"kind":"deny","note":"…"|null}`,
`{"kind":"answers","answers":{"<question id>":["<label or own words>"]}}`,
`{"kind":"approve"}` or `{"kind":"send_back","note":"…"}`. Every question needs one.

A stopped chat is continued by `send`, whatever its incarnation then becomes.

**Taken, then done.** Bridge checks the signature, `op`, `run`, `action_id` and the
fields, writes the number down, and answers `{"taken":true}`. Only then it acts.
Then comes `{"push":"outcome","action_id","state","code","words","result"}`:

- `done`, with `result`;
- `refused`, with `words` and a `code`: `stale` (another incarnation), `card_closed`,
  `cards_changed`, `queue_changed`, `value_changed`, `not_running`, `not_offered`,
  `does_not_fit`, `part_unknown`, `not_here`, `failed`;
- `unknown`: Bridge ended after it had written the number down and before it wrote
  down the end. It is never done again.

`op: outcome` gives the same at any time, and `taken` while it is not done yet.
Numbers are kept for 30 days. What acts on one chat is done in the order it was
taken, and checked again at that moment.

## Notices

`{"push":"notice","run","number":5,"at","chat","kind":"waiting","title","text"}`, with
`kind` `waiting`, `finished` or `ended`. Only for a chat whose switch is on. Numbers
begin at 1 with each `run`. A notice comes again with every new connection until ten
minutes after `at`; there is no answer to it. The service posts each `number` of a
`run` once.

## Not in version 1

`backlog`, `agents`, `start_from_task`, `triage`, `attach`, `delete`, `update`. `hello`
says in `can` what there is. Nobody asks for what is not in it.
