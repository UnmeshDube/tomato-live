# Dispatch

Revision 005 creates the logged tomato_dispatch queue and the order's dispatch phase. READY sends a message in the same transaction. Only the current generation may create an offer. Cancellation invalidates previous generations. A queue read is a temporary lease. The consumer must commit useful work before deleting the leased message.

Before downgrading, stop producers and consumers, drain outstanding work and preserve dispatch evidence. Revision 005 rollback drops both queue and state. Reverting the API alone leaves them intact.

## Matching

Start the independent worker with `uv run python -m app.workers.dispatch`. It commits the pgmq lease, then locks the order and verifies the generation before searching around pickup. A second check after locking the selected rider serializes the two-offer bound. Offers consume no delivery slots. Empty rounds use delayed messages and stop after ten consecutive unsuccessful searches. Visibility is 15 seconds, independent of the 30-second acceptance deadline. Revision 006 adds disposable worker heartbeats and retained offer history. Rollback loses that history.

## Accepting an offer

Resolve immutable IDs and lock order, dispatch state, rider, latest location and offer in sequence. A successful retry returns the existing assignment even if the delivery later ends. New claims guard the rider increment with one database wall-clock reading after the waits. A partial unique index prevents two active assignments for one order. Revision 007 retains each start version to reconstruct peak occupancy. Downgrade loses assignment history and must never run with occupied slots.

## Recovery

The worker checks overdue or newly ineligible offers on startup and during polling. It takes locks in the same order as acceptance and rechecks the exact offer before resolving it. A declined or expired offer queues another candidate in the same round. Distinguish an exhausted round from no current supply.

Run `uv run python -m scripts.dispatch_ops` with trusted operator access to inspect the backlog, heartbeat and parked IDs. After correcting the underlying issue run `uv run python -m scripts.dispatch_ops --redrive ORDER_UUID`. An active or terminal order cannot be redriven. Failures back off and park at five attempts. Invalid messages go to the pgmq archive. Database outages leave the lease to expire.

## Releasing capacity

Enable dispatch after migration 007. Delivery and cancellation lock the order first, invalidate outstanding work, then lock the affected rider. Only an open assignment can acquire an end version. If that update returned a row, decrement capacity once in the same transaction. A stale successful accept retry can report the original assignment without opening another slot. After pickup, ordinary cancellation is forbidden.

## Optional two-order routes

Set ENABLE_BATCHING=true on API and worker after migration 009. The worker finds two already-assigned READY orders from one restaurant and locks both in ascending UUID order before the rider. Both directions are evaluated. Stop one receives a direct trip. The restaurant-to-first-to-second distance must be at most 1.20 times the direct second trip. The shorter valid route wins, with UUID tie-breaking. No additional slot is consumed. Both pickups precede deliveries. The assigned rider alone can read GET /api/riders/{id}/route. ETA may include remaining intermediate distance but never another customer's order ID or location. Finish existing batches before downgrading 009, which removes their route metadata.

## Optional surge ranking

Set ENABLE_SURGE=true on the worker. Demand counts nearby QUEUED or OFFERED orders and supply sums free slots from enabled, available, fresh riders in the same radius. Only when demand exceeds supply, add a distance penalty equal to half the radius times (1 − supply/demand) times (active + pending)/capacity. This favors riders with less work. Eligibility, deadlines and fares stay unchanged. Distance and then rider ID break ties. Matching remains nearest-first by default. The extra counts cost database work, so benchmark before enabling on a hosted service.
