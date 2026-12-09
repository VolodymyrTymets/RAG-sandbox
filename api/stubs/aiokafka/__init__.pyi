# aiokafka ships no type information and has no stub package. These stubs cover only what app/ and tests/ call
# (RAG-1.5, RAG-3.2); add the signature here, from the installed source, when more is used.

class RecordMetadata:
    topic: str
    partition: int
    offset: int

class AIOKafkaProducer:
    def __init__(
        self,
        *,
        bootstrap_servers: str = ...,
        request_timeout_ms: int = ...,
        acks: int | str | None = ...,
        enable_idempotence: bool = ...,
    ) -> None: ...
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def send_and_wait(
        self, topic: str, value: bytes | None = ..., key: bytes | None = ...
    ) -> RecordMetadata: ...

__all__ = ["AIOKafkaProducer", "RecordMetadata"]
