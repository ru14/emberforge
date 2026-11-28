"""Every error EmberForge raises on purpose, in one place."""


class EmberForgeError(Exception):
    """Base class: catch this to handle any expected pipeline failure."""


class ModelNotConfigured(EmberForgeError):
    """The Muse Ember endpoint, key or model name is missing."""


class BudgetExceeded(EmberForgeError):
    """A model call could take spending past the configured cap, so it was refused."""


class SandboxError(EmberForgeError):
    """The generated API could not be built, started or reached."""


class PatchRejected(EmberForgeError):
    """A proposed repair was malformed or tried to touch files it may not change."""


class ContractViolation(EmberForgeError):
    """A spec, or a running API, does not match the agreed contract."""


class ScenariosTampered(EmberForgeError):
    """The locked scenario files changed after they were fingerprinted."""
