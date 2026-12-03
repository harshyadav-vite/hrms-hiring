"""Event labels of the blacklist app (CONTRACTS 4.8). Plain language, masked values only."""

LABELS: dict[str, str] = {
    "blacklist.entry.added": "Added {email_masked} {phone_masked} to the blacklist",
    "blacklist.entry.removed": "Removed {email_masked} {phone_masked} from the blacklist",
    "blacklist.entry.add_refused": (
        "Refused to add {email_masked} {phone_masked}: already blacklisted"
    ),
    "blacklist.entry.remove_refused": "Refused to remove an entry: it was already removed",
    "blacklist.entry.bulk_removed": (
        "Bulk removal from the blacklist: {succeeded} done, {failed} failed"
    ),
}
