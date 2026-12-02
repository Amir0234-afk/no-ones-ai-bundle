from notostack.catalog import Limits, Model


def model(model_id, tier, context_tokens=None, limits=None, provider="test"):
    return Model(id=model_id, tier=tier, provider=provider, context_tokens=context_tokens, limits=limits)


def limits(requests=None, tokens=None, window=60):
    return Limits(requests_per_window=requests, tokens_per_window=tokens, window_seconds=window)
