# Dispatch

Revision 005 creates the logged tomato_dispatch queue and the order's dispatch phase. READY sends a message in the same transaction. Only the current generation may create an offer. Cancellation invalidates previous generations. A queue read is a temporary lease. The consumer must commit useful work before deleting the leased message.

Before downgrading, stop producers and consumers, drain outstanding work and preserve dispatch evidence. Revision 005 rollback drops both queue and state. Reverting the API alone leaves them intact.

## Matching

Start the independent worker with `uv run python -m app.workers.dispatch`. It commits the pgmq lease, then locks the order and verifies the generation before searching around pickup. A second check after locking the selected rider serializes the two-offer bound. Offers consume no delivery slots. Empty rounds use delayed messages and stop after ten consecutive unsuccessful searches. Visibility is 15 seconds, independent of the 30-second acceptance deadline. Revision 006 adds disposable worker heartbeats and retained offer history. Rollback loses that history.

## Accepting an offer

Resolve immutable IDs and lock order, dispatch state, rider, latest location and offer in sequence. A successful retry returns the existing assignment even if the delivery later ends. New claims guard the rider increment with one database wall-clock reading after the waits. A partial unique index prevents two active assignments for one order. Revision 007 retains each start version to reconstruct peak occupancy. Downgrade loses assignment history and must never run with occupied slots.
