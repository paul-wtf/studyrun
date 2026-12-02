export const POLL_MS = 3_000;
export const WAITING_POLL_MS = 60_000;

export const pollDelay = (waitingReason: string | null | undefined) => (waitingReason ? WAITING_POLL_MS : POLL_MS);
