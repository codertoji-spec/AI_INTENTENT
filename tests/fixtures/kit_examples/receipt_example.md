### intentc receipt
**6 intents · 4 verified · 1 failed · 1 unverified**

**Needs you**
- ❌ INT-0007 "Only admin users may see user emails."
  test_non_admin_never_sees_email failed: email found in GET /users?search=ali
- ⚠️ INT-0008 "Profile photos must be under 5MB." (no approved check)

**Intent changes**
- INT-0001 → INT-0007 "Never show email" → "Only admins see email" (approved by human)
