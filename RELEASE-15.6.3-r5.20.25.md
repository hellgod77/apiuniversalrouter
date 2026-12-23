# 15.6.3-r5.20.25 · Model setup and Playground

The ZIP opens directly into the destination. It contains the whole application. Extract into a clean staging directory to avoid mixing releases. It contains no database, private keys or environment. Keep existing data and encryption keys outside the application. This is an unsigned source build. It does not replace a signed updater release.

## Set up a model

1. Open Models. Administrators can choose the account at the top or go to Admin → Users → Models & keys.
2. Select Create model. Enter the public ID your clients will request. Add a provider connection in the builder, or use a saved source or local engine.
3. Choose operations individually or start with a pair. For example, select Chat + vision. Choose an upstream chat model on one connection and an image-capable model on another. Add image generation, speech or other operations as needed. The same upstream model can be used on separate endpoints. Within an operation, add routes and set their order and input triggers. Use Rules & limits for advanced policy. Each operation supports up to 12 routes.
4. Save and inspect the verification report. Discovery does not prove inference quality. Link the model to a specific client key or manage groups. Creating a key here requires password confirmation and creates a full-access key with no model grants. Use Workspace for read-only keys. Only administrators can change inference permissions. Removing a direct grant leaves any inherited access intact.
5. Use Test beside an eligible key. Review the exact account, model, operation and key before running. Providers may charge for requests. For vision attach an image. Provider drafts use the provider credential directly. Saving a successful draft is optional. Use the model test for scoped runs. The separate speech and transcription studios use the signed-in user's library.
6. Copy the API base URL and model ID from model access. The provider credential stays on the server. Setup guide provides offline instructions. Ask Router AI uses the existing administrator assistant when configured. Review the question before sending.

## Operator notes

Update the backend and web files together. The new model links edit a single direct grant and preserve other selections. Playground accepts an optional key_id and fails closed when the specified key cannot run the model. Existing calls without a key ID retain automatic selection. No database migration is introduced. Back up application and data before deployment. To roll back, restore the previous r5.20.24 application with its original environment. Link and model changes made by users persist independently of rollback.
