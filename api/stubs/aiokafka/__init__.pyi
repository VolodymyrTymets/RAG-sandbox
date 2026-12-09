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

class TopicPartition:
    topic: str
    partition: int
    def __init__(self, topic: str, partition: int) -> None: ...

# The library's record is generic over key and value; this project reads bytes and never sets a deserializer (RAG-3.3).
class ConsumerRecord:
    topic: str
    partition: int
    offset: int
    key: bytes | None
    value: bytes | None

class AIOKafkaConsumer:
    def __init__(
        self,
        *topics: str,
        bootstrap_servers: str = ...,
        group_id: str | None = ...,
        request_timeout_ms: int = ...,
        auto_offset_reset: str = ...,
        enable_auto_commit: bool = ...,
    ) -> None: ...
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def getmany(
        self,
        *partitions: TopicPartition,
        timeout_ms: int = ...,
        max_records: int | None = ...,
    ) -> dict[TopicPartition, list[ConsumerRecord]]: ...
    async def commit(self, offsets: dict[TopicPartition, int] | None = ...) -> None: ...
    async def topics(self) -> set[str]: ...

__all__ = [
    "AIOKafkaConsumer",
    "AIOKafkaProducer",
    "ConsumerRecord",
    "RecordMetadata",
    "TopicPartition",
]
