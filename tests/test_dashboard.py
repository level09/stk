"""The dashboard: whose activity it shows, and what it says needs attention."""

import unittest

from quart_security import hash_password

import stk.extensions as ext
from stk.app import Stk
from stk.extensions import Base
from stk.settings import TestingConfig
from stk.tasks.models import Job
from stk.user.models import Activity, Role, User


class DashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = Stk(__name__, config=TestingConfig)
        async with ext.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with ext.async_session_factory() as db:
            password = hash_password("Password123!", app=self.app)
            admin = User(email="admin@example.com", active=True, password=password)
            admin.roles.append(Role(name="admin"))
            member = User(email="member@example.com", active=True, password=password)
            db.add_all([admin, member])
            await db.flush()
            db.add_all(
                [
                    Activity(user_id=admin.id, action="Role Create", data={"a": 1}),
                    Activity(user_id=member.id, action="Note Create"),
                    Job(name="send_invoice", payload={}, status="failed"),
                ]
            )
            await db.commit()

    async def asyncTearDown(self):
        await ext.engine.dispose()

    async def dashboard(self, email):
        client = self.app.test_client()
        await client.get("/login")
        async with client.session_transaction() as cookie:
            token = cookie["_csrf_token"]
        await client.post(
            "/login",
            form={"email": email, "password": "Password123!", "csrf_token": token},
        )
        response = await client.get("/dashboard/")
        self.assertEqual(response.status_code, 200)
        return await response.get_data(as_text=True)

    async def test_a_member_sees_only_their_own_activity_and_no_jobs(self):
        page = await self.dashboard("member@example.com")
        self.assertIn("Note Create", page)
        self.assertNotIn("Role Create", page)
        self.assertNotIn("admin@example.com", page)
        self.assertNotIn("failed this week", page)
        self.assertIn("protected by a password only", page)

    async def test_an_admin_sees_everyone_and_the_failed_job(self):
        page = await self.dashboard("admin@example.com")
        self.assertIn("Note Create", page)
        self.assertIn("Role Create", page)
        self.assertIn("1 job failed this week", page)


if __name__ == "__main__":
    unittest.main()
