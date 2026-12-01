/**
 * Headers for requests that only poll (the notification bell, the `/me` re-read). The server does not
 * count them as activity, so polling cannot keep an idle session alive (CONTRACTS 13.1, AS-55).
 */
export const BACKGROUND_HEADERS = { "X-HRMS-Background": "1" } as const;
