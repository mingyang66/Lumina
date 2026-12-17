import os
import unittest
import uuid

from lumina.single_instance import SingleInstance


@unittest.skipUnless(os.name == 'nt', 'Windows named mutex')
class SingleInstanceTests(unittest.TestCase):
    def test_second_acquire_fails_until_first_owner_releases(self):
        name = f"Local\\Lumina-test-{uuid.uuid4().hex}"
        first = SingleInstance(name)
        second = SingleInstance(name)
        third = SingleInstance(name)
        try:
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
            first.close()
            self.assertTrue(third.acquire())
        finally:
            first.close()
            second.close()
            third.close()

    def test_acquire_is_idempotent_while_owned(self):
        instance = SingleInstance(f"Local\\Lumina-test-{uuid.uuid4().hex}")
        try:
            self.assertTrue(instance.acquire())
            self.assertTrue(instance.acquire())
        finally:
            instance.close()


if __name__ == '__main__':
    unittest.main()
