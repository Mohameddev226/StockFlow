from django.contrib.auth.hashers import Argon2PasswordHasher


class SmallServerArgon2Hasher(Argon2PasswordHasher):
    """Argon2id above OWASP's minimum of 19 MiB and two passes.

    Django's own setting takes 100 MB for every sign-in, and PBKDF2 takes 13
    seconds on a free Render server, which has a tenth of a processor.
    """

    memory_cost = 32 * 1024
    time_cost = 3
    parallelism = 1
