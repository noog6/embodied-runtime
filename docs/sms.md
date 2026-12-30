# Twilio SMS and inbound MMS images

## Outbound camera pictures

When a camera and SMS are enabled, operator dialogue may capture one fresh JPEG and
send that exact retained frame as an MMS. Capture is a read-only acquisition and
does not itself authorize sending; delivery is a separate, single operator effect.
It does not invoke visual interpretation. Provider acceptance only proves that
Twilio accepted the API request, not that a handset received the message.

To enable outbound pictures, set optional `TWILIO_PUBLIC_MEDIA_BASE_URL` to the
trusted public HTTPS **origin** that maps
to the SMS HTTP listener (for example, `https://example.ngrok-free.app`, with no
path). The runtime never derives this origin from request headers. It stages only
runtime-retained camera or [Workspace image snapshots](workspace-images.md) at
unpredictable bearer URLs under `/outbound-media/`. Twilio `GET` and `HEAD` fetches
serve exact JPEG or PNG bytes with `image/jpeg` or `image/png`, respectively.
Loading and sending a saved image requires no camera or vision request.

Staging is volatile and bounded for small hardware: at most four images and 12 MiB
total, each no larger than 4 MiB, for 15 minutes. Capacity is rejected rather than
evicted. Failed provider submissions remove their staged image; accepted or
uncertain submissions remain for the fetch window. A periodic reaper removes
expired bytes even when Twilio makes no further request. Shutdown removes all bytes
and nothing is replayed after restart. The aiohttp access log is disabled because
request paths contain bearer credentials; sanitized method/status records remain.

Physical acceptance procedure:

1. Configure Twilio and the public HTTPS origin, then expose the existing listener
   through ngrok.
2. From SMS, voice, and console in separate turns, ask: “Send me a picture of what
   you're looking at.”
3. Verify one MMS arrives at the configured operator number and the normal reply
   remains on the originating channel.
4. Test camera contention and a missing public-media setting produce honest
   failures and no MMS.

SMS is a provider transport mapped to `remote_text`; it is not a new cognition
authority. A valid Twilio webhook signature authenticates the request received
from Twilio, not the human holding the originating telephone. P1's transport
identity policy classifies an exact match with the one configured operator number
as `operator`; every other sender is ignored before cognition.

Accepted messages enter the existing bounded operator cognition path as
`remote_text`, `dialogue`, `bounded_turn`, `operator`, with a response expected.
The configured `InteractionEnvironment` is unchanged. Replies are direct dialogue
responses only: SMS is not an autonomous notification or general delivery route.

## First-light setup

For a managed Pi deployment, use the wizard's [hardened ngrok ingress](ngrok-ingress.md):
cloud Twilio signature verification, an exact route/method allowlist, and separate
webhook/media limits. The ad-hoc first-light tunnel below does not install that
policy and should not be used as the unattended deployment workflow.

1. Install optional dependencies: `python -m pip install -e '.[twilio]'`.
2. Create, protect, and source `~/.config/embodied-runtime/twilio.env` exactly as
   described in [secrets](secrets.md).
3. Start the runtime with SMS opted in, for example:
   `python main.py --config config/mira-agentic.toml --sms`.
4. In another shell on the same host run `ngrok http 8080`.
5. Append `/sms` to ngrok's HTTPS forwarding host. Set that exact URL as
   `TWILIO_WEBHOOK_URL` and in Twilio Console under **Phone Numbers → selected
   number → Messaging → A MESSAGE COMES IN → Webhook → HTTP POST**.
6. Send a text from the exact configured operator number.

Signature validation always uses the exact configured `TWILIO_WEBHOOK_URL`, never
the local aiohttp URL or forwarded headers. When an ngrok URL changes, update the
Twilio Console, `TWILIO_WEBHOOK_URL` in the protected file, and the sourced shell
environment. Managed deployment and edge acceptance are described in
[startup](startup.md) and [ngrok ingress hardening](ngrok-ingress.md).

## Bounded behavior

The service owns one aiohttp listener and one sequential worker. It acknowledges
accepted webhooks immediately with empty TwiML. Its FIFO holds 16 accepted messages;
a full queue returns 503 without deduplicating the rejected message. A bounded
256-entry FIFO cache suppresses accepted `MessageSid` duplicates. The
queue state is volatile. Durable conversation-media ingestion state separately
tracks partial intake and claimed/completed analysis. Partial retries reuse saved
attachments and recover missing indices, including after restart; completed or
indeterminate analyses are not replayed while their bounded state records remain.
A crash before the worker starts can still lose queued work.

Plain SMS behavior is unchanged. MMS accepts up to four JPEG, PNG or WebP images
by default, with or without a caption, preserving attachment index order. Count
is configurable through `[vision] max_images`; oversized counts return HTTP 413.
The signed webhook queues only Twilio media references and returns immediately.
The sequential worker authenticates only to validated Twilio Message Media URLs;
the existing restricted CDN redirect handling is unchanged. Declared and streamed
sizes are independently bounded to 4 MiB per image, with aggregate byte/pixel
limits and raster validation. Unsupported MIME types return HTTP 415.

Each image also has existing decoded-raster ceilings: at most 4096 pixels on
either side and 4,194,304 pixels in total. For example, a 4032×3024 phone photo
exceeds the pixel limit even when its compressed JPEG is smaller than 4 MiB.
These application limits are separate from ngrok's 64 KiB declared webhook-body
limit: the signed MMS webhook contains media references, and the Pi downloads
the actual images from Twilio afterwards.

Some phone JPEGs are identified by Pillow as [Multi Picture Object (MPO)](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html#mpo)
files containing a primary still plus additional pictures. At SMS intake only,
the downloader converts an MPO's primary picture into one standard RGB JPEG,
applies its EXIF orientation, and omits auxiliary pictures and metadata. It
never decodes secondary pictures. Original primary dimensions/pixels are checked
before decoding, and both the source download and JPEG output are bounded to
4 MiB. Oversized pictures are rejected rather than resized. The normalized JPEG
is validated, passed to cognition and retained under the existing policy, so its
content version describes those normalized bytes. The log records only
`source_format=MPO target_format=JPEG status=normalized` and the output byte count.
Ordinary JPEG/PNG/WebP bytes are unchanged; other multi-frame formats remain
rejected, and shared workspace/raster validation remains strict.

For diagnosis, `inbound ... media=1 ... status=accepted` followed by
`media ... status=partial` means the webhook reached the application and failed
during media handling. Fixed reason codes distinguish `media_too_large` (encoded
bytes), `image_dimensions_exceed_limit` (per-image dimensions/pixels),
`invalid_raster_image`, `media_type_mismatch`, `media_auth_failed`,
`invalid_media_redirect`, `media_download_timeout` and other download failures.
The zero-based `attachment` index and fixed `stage` identify the failing step;
unexpected errors keep the generic `invalid_or_oversized_media` reason. Logs do
not include raw exception messages, media URLs, headers or credentials. As a
diagnostic, send one JPEG resized to 1024×1024 or smaller and under 4 MiB, then
compare its result with the original photo; do not increase ingress limits based
only on the generic failure message.

Accepted image bytes are automatically retained under the configurable
[conversation-media policy](conversation-images.md), separately from Job workspaces.
Dialogue stores lightweight references, and selected pixels can be reanalyzed after
restart. Receipt times never claim capture times. Retention grants no workspace
save or image-delivery authority. Failed/disabled persistence is reported and
current-turn analysis can continue. The attachment remains operator-supplied input,
not evidence of a camera observation. Mira replies by ordinary text SMS.

Replies longer than 1,600
characters are not truncated or split; the runtime makes at most one send using a
short deterministic explanation. Empty responses are not sent. Cognition failure
gets no SMS response. Provider sending runs off the asyncio event loop, has one
attempt, and has no retry queue, delivery callback, or receipt polling. When conversation
history is enabled, request-correlated attempts and provider acceptance/rejection or
uncertainty are retained as described in [conversation continuity](conversation-history.md).
Provider acceptance does not establish handset delivery; no raw provider payload or
message body is copied into the delivery ledger. Explicit report submissions retain
`kind: report` and the exact JobRun or Workspace path/content-version source from the
acquired snapshot, independently of provider acceptance or uncertainty.

By default raw runtime logs intentionally contain the text of accepted configured-operator
messages and successfully sent replies, notifications, and operator deliveries for
development observability. Text uses an escaped, single-record `text=` representation.
With the local inventory handler installed, inbound and direct reply bodies are redacted for all messages.
Bodies from rejected requests and external participants are not logged. Credentials,
full phone numbers, headers, forms, media URLs, and the configured public URL remain
excluded. Effective diagnostics expose structural listener settings and booleans for
private-value availability, never those values. Cognition-facing
`inspect_run_history` withholds content-bearing `text=` lines before matching, so the
raw logging does not create a conversation-history retrieval path; run history remains
operational evidence rather than a conversation replay or archive.

## Operator inventory

In v0.4.0 talk to Cog in your own words. Direct lab commands are reserved
for the local console. SMS never invokes the command interpreter or dispatches
a broker request directly, even with legacy console settings. For example,
ask “What have we got?” followed by “Where is the motor?” Cog can gather
multiple pages, request details and check spares before answering. A general
list should give short names and quantities. A partial list must be identified.

Standing access requires LAB_CONVERSATION=both, LAB_INVENTORY=lab.v1 and
LAB_TOOLS=v3 with the matching v0.4 broker. Set LAB_CONVERSATION=console
and restart to withdraw SMS access. An in-flight write may still finish.
Signature, account, destination, sender and duplicate-field checks precede
dialogue. Someone with the trusted phone can still ask Cog to change stock.

Selected inventory fields and photos can reach the configured model.
Summary reads send names and quantities. Detailed reads can include locations,
conditions and assignments. Keep secrets out of messages, labels and images.
The broker binds each write to the provider request. After an uncertain
reply ask Cog to check stock before sending a new instruction. The original
receipt stays local. Use the console for administrative reconciliation.

Send a single photo, then “Add the item in the recent picture to our
inventory. We only have 1 of them”. Cog can inspect the latest single
MMS image from this operator channel within ten minutes. Images alone
cannot add stock. The proposed label is untrusted. Check it before
supplying the location or reply “cancel”. A lost, expired, deleted,
multiple or unavailable image requires fresh input. As of v0.3.1, including both the quantity and
physical location in an explicit photo intake can immediately commit
the lot. To review the label first, omit the location. A media reference
such as “attachment 1” is rejected. Give the product name if identification
fails. Check the reported name, quantity and location.

For a pending lot, “It is on my current work desk” can supply “work desk”.
If the reply asks for a physical location again, clarify within the original
ten minutes. “Store it in the inventory” gives no physical location.

In v0.3.2 the operator can also request intake first. For example, send
“Add one item from my next photo. It doesn't work and it is on my desk”.
Wait for the request for a photo. Send one uncaptioned image next within
ten minutes. The model can identify the item, but cannot replace the
operator's count, condition or place. If a place is missing, supply it
when prompted. Another message, multiple images or restart ends the
pending photo request. An unsolicited image alone cannot authorize a write.

For a [recent intake](console.md#operator-choice-in-v032), identify
the item when reporting a fault. Ask Cog to verify the new condition on the same lot. A search response never confirms an update.

### Conversational intake in v0.3.3

Cog interprets the whole operator message. For example, “Hold off on the
sample. Instead add 1item from my next picture. It is on my desk” can
request a future photo even when a different photo was just discussed.
Check the acknowledgement for count, location and condition. If wrong,
send cancel before any photo. Wait for confirmation and verify the lot.
A request about the previous picture lets Cog select the recent MMS
for inspection. Merely mentioning a picture no longer reloads it.

Wording and tool choice are model decisions and can be wrong. If the
response is unclear, check stock before retrying. For a precise local
operation use an explicit lab command at the console.

### Checking condition in v0.4.1

Ask naturally, for example “Is anything not working?” Cog can check the
whole inventory in one read. A general stock list includes untested
items. Only the separate availability result establishes spare totals.
No recorded defect does not establish that an item works. An operator
report can disagree with the recorded condition. Explain that difference
and keep the record unchanged during an investigation.

An all-stock condition check shares totals and up to eight flagged item
examples with the configured model. Detailed inspection can also include
locations and assignments. Use the console for local-only administration.

### Changing a recorded condition in v0.4.2

“Mark the DDR4 RAM defective” can identify a longer product name. Cog can
investigate before acting on the same request. If multiple lots match,
give a distinguishing description in a new instruction. If stock changed,
ask for a fresh check. A question about faulty stock or advice alone should
leave records unchanged. Cog should distinguish a reported failure from
the saved condition and seek details for item-specific recommendations.
