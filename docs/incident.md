# Training incident • replay and conflicting payload

**Impact.** Duplicate deliveries could inflate access-denied counts. This controlled test used two synthetic tenants and no customer data.

**Timeline.** T0: accept one event for amber. T1: retry its ID unchanged. T2: send a different event under the same ID. T3: use the ID in jade, then drain the queue twice. In a separate concurrency run, send twenty identical deliveries from six threads.

**Root cause under test.** Treating an existing key as unconditional success hides changed payloads. The mutation that changes 409 to 200 was detected by the test suite. Retries alone cannot establish malicious intent.

**Containment and recovery.** Reject conflicting content, require a tenant-scoped key, retain valid independent events. Restore to a separate database, check integrity and drain the pending job. Preserve the original.

**Evidence.** Local tests observed one 202 and nineteen 200s under concurrent retry, one event retained, and one alert in the restored copy while the source retained its pending job. Reproduce with make test. No production incident occurred.

**Lessons.** Track conflict rates independently of duplicate retries. Instrument the gap between audit and queue writes before considering a deployment.