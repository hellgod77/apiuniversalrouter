# 4My Model Router 15.6.3-r5.20.22

## Model access for API keys

In **Workspace → API keys**, use **Model groups** to create a named set. Pick one or more groups when issuing a key, or choose **Model access** on an existing key to edit its groups and individual models. The key sees the union of these selections within its account's permissions. Group changes apply to every linked key immediately. Removing the last grant leaves an empty model list. A new key without selections cannot run models, even with an exact model ID.

Upgrading preserves the existing access of unrestricted keys as an editable snapshot called **Existing models**. Models added later require an explicit grant. Existing explicit selections and expiration dates stay in place.

New keys default to **Never** for an administrator and **60 days** for other accounts. Enter a whole number of days from 1 to 3650, or **-1** for no expiry. The same defaults apply when creating agent links. The one-time credential file can be downloaded once. Afterward, use the key directly until it expires or you revoke it.

The same access checks apply to discovery and direct requests through /v1 and /api/v1, including provider paths, audio and Decisions. The access tables are additive. Before reverting to an older release, materialize group grants as individual selections for keys that use groups.
