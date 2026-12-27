# Dispatch

Revision 005 creates the logged tomato_dispatch queue and the order's dispatch phase. READY sends a message in the same transaction. Only the current generation may create an offer. Cancellation invalidates previous generations. A queue read is a temporary lease. The consumer must commit useful work before deleting the leased message.

Before downgrading, stop producers and consumers, drain outstanding work and preserve dispatch evidence. Revision 005 rollback drops both queue and state. Reverting the API alone leaves them intact.
