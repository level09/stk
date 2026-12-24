"""Deleting a user removes the account's own rows and never history or records."""

import tempfile
import unittest

from sqlalchemy import Column, ForeignKey, Integer, func, select

import stk.extensions as ext
import stk.files.models
from stk.app import Stk
from stk.settings import TestingConfig
from stk.testing import signed_in_client
from stk.user.models import Activity, Base, OAuth, Role, Session, User


class Visit(Base):
    """An app's own table, pointing at the user without a cascade."""

    __tablename__ = "deletion_test_visit"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("user.id"), nullable=False)


def tearDownModule():
    # Base is shared by every test in the process.
    Base.metadata.remove(Visit.__table__)


class UserDeletionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)

        class Config(TestingConfig):
            SECRET_KEY = "test-secret"
            SECURITY_PASSWORD_SALT = "test-salt"
            STK_ENABLE_AGENT_LOGIN = True
            SQLALCHEMY_DATABASE_URI = f"sqlite+aiosqlite:///{folder.name}/test.db"

        self.app = Stk(__name__, config=Config)
        self.addAsyncCleanup(ext.engine.dispose)
        async with ext.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with ext.async_session_factory() as db:
            role = Role(name="admin")
            db.add(User(email="a@example.com", password="x", active=True, roles=[role]))
            user = User(email="u@example.com", password="x", active=True, roles=[role])
            db.add(user)
            await db.commit()
            self.user_id = user.id
        self.admin = await signed_in_client(self.app, "a@example.com")
        # Leaves the sign-in record that used to block deletion.
        await signed_in_client(self.app, "u@example.com")

    async def add(self, row):
        async with ext.async_session_factory() as db:
            db.add(row)
            await db.commit()

    async def count(self, model, column="user_id"):
        async with ext.async_session_factory() as db:
            return await db.scalar(
                select(func.count())
                .select_from(model)
                .where(getattr(model, column) == self.user_id)
            )

    async def delete(self):
        return await self.admin.delete(f"/api/user/{self.user_id}")

    async def test_account_rows_go_with_the_user(self):
        await self.add(
            OAuth(provider="github", provider_user_id="1", user_id=self.user_id)
        )
        self.assertEqual(await self.count(Session), 1)
        self.assertEqual((await self.delete()).status_code, 200)
        for model in (Session, OAuth):
            self.assertEqual(await self.count(model), 0)
        self.assertEqual(await self.count(User, "id"), 0)

    async def test_history_files_and_app_records_block_it(self):
        for row in (
            Activity(user_id=self.user_id, action="Approved"),
            stk.files.models.File(
                user_id=self.user_id,
                sha256="0" * 64,
                size=1,
                content_type="text/plain",
                filename="a.txt",
            ),
            Visit(user_id=self.user_id),
        ):
            with self.subTest(type(row).__name__):
                model = type(row)
                await self.add(row)
                response = await self.delete()
                self.assertEqual(response.status_code, 409)
                self.assertIn("Active", (await response.get_json())["message"])
                # Nothing was removed on the way to the refusal.
                for kept in (model, Session):
                    self.assertEqual(await self.count(kept), 1)
                self.assertEqual(await self.count(User, "id"), 1)
                async with ext.async_session_factory() as db:
                    await db.delete(await db.get(model, row.id))
                    await db.commit()


if __name__ == "__main__":
    unittest.main()
