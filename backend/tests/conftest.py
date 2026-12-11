from __future__ import annotations

import os
from uuid import uuid4

import pytest
from pymongo import MongoClient

from app.crypto.keys import KeyRing, SigningKey
from app.crypto.encryption import EncryptionKeyring
from app.repositories.mongo_ledger import MongoLedgerRepository

TEST_DATABASE_NAME = "medchain_test_" + uuid4().hex


@pytest.fixture
def signing_key() -> SigningKey:
    return SigningKey.generate("test-key-01")


@pytest.fixture
def keyring(signing_key: SigningKey) -> KeyRing:
    return KeyRing({signing_key.key_id: signing_key.public_key_b64})


@pytest.fixture
def encryption_keyring() -> EncryptionKeyring:
    return EncryptionKeyring.generate("test-encryption-01")


@pytest.fixture
def mongo_repo(tmp_path, signing_key: SigningKey, keyring: KeyRing, encryption_keyring: EncryptionKeyring):
    url = os.environ.get("MONGODB_URL", "mongodb://localhost:27017/?replicaSet=rs0")
    client = MongoClient(url, serverSelectionTimeoutMS=5000, tz_aware=True)
    client.admin.command("ping")
    database_name = TEST_DATABASE_NAME
    repository = MongoLedgerRepository(
        client=client,
        database_name=database_name,
        signing_key=signing_key,
        keyring=keyring,
        encryption_keyring=encryption_keyring,
        checkpoint_dir=tmp_path / "checkpoints",
    )
    try:
        yield repository
    finally:
        for collection_name in repository.db.list_collection_names():
            repository.db[collection_name].delete_many({})
        client.close()
