# Custom Provider Modules

Python files in this directory are executed in the shared Tank runtime namespace
before request-execution and route modules load. They are syntax-checked and hot
reloaded when changed through the administrator console.

Register an image caller with the same slug used by its provider definition:

```python
def run_example_caller(plan):
    # Translate the normalized plan, call the provider, and return its raw output.
    raise NotImplementedError


register_provider_driver("example", image_caller=run_example_caller)
```

Do not register FastAPI routes from a hot-reloaded module. Put stable route
surfaces in the core and keep provider modules limited to provider translation,
schema handling, transport, polling, and provider-specific retry decisions.
