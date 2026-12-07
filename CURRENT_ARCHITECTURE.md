# CyberLab-Agent — Current Architecture

> **حالة الوثيقة:** تدقيق المرحلة الأولى من تحديث المعمارية.
>
> **النطاق:** الفرع `work/FRIENDLY-DIALOGUE-REPAIR-01`، كما كان في `f274a838324982326da2aeca520749e57677925f`.
>
> **القاعدة:** هذه الوثيقة تصف الشيفرة الموجودة ومساراتها الفعلية. لا تفترض أن وجود مجلد أو ملف يعني أنه جزء من المسار الحي.

## 1. الخلاصة التنفيذية

CyberLab-Agent تطبيق Python طرفي يعمل افتراضياً كعملية واحدة. نقطة الدخول هي `run.py`، ويملك `Agent` دورة الحياة الرئيسية. بعد الإقلاع، يمر الإدخال النصي من واجهة الطرفية إلى `Agent.run()`، ثم إلى `ConversationManager.process()` بوصفه المسار الحواري الأساسي.

قرار التوجيه النهائي يصدر من `ConversationManager` في كائن `RouteDecision` مجمد. الطلبات التشغيلية تُسلّم إلى `Orchestrator`، بينما تُعالج الطلبات الاجتماعية والمعرفية وتاريخ الحوار داخل طبقات الحوار والذاكرة المناسبة. لا يقبل `Orchestrator` طلباً تشغيلياً خاماً دون قرار توجيه، ولا يقبل `EventLoop` إلا `PreparedExecutionRequest` مصرحاً له.

يوجد أساس واضح لمبدأ «رسالة واحدة ← قرار واحد ← مالك واحد»، لكنه محاط بعدد كبير من واجهات التوافق القديمة، وخدمات متعددة تحمل أسماء متقاربة، ومسارات تاريخية ما زالت موجودة في الشجرة. لذلك فالخطوة التالية يجب أن تكون تحليل الفجوات وحدود الملكية، لا إعادة تسمية أو نقل ملفات عشوائياً.

## 2. مسار الإقلاع ودورة الحياة

```text
run.py
  ├─ ينشئ state.json عند غيابه
  ├─ Agent()
  ├─ Agent.boot()
  │    ├─ BootUI.start()
  │    ├─ ProjectMetadata / MASTER_REF
  │    ├─ AgentState.load()
  │    ├─ Database.connect() + integrity_check()
  │    ├─ MemoryStore(Database)
  │    │    ├─ Session
  │    │    ├─ TaskHistory
  │    │    ├─ Lessons
  │    │    └─ ConversationArchive
  │    ├─ health_check
  │    ├─ MemoryStore.start_session()
  │    ├─ EventLoop(state, db, session, memory)
  │    ├─ ContextStore()
  │    ├─ Orchestrator(agent, context)
  │    ├─ DNICore()
  │    ├─ DialogueMemory(context)
  │    ├─ ConversationManager(orchestrator, dialogue_memory, dni)
  │    ├─ runtime integration (اختياري)
  │    └─ استكشاف الجلسات المحفوظة وعرض آخر نافذة UI
  └─ حلقة prompt
       ├─ show_pending_session("session N") للعرض التفصيلي
       ├─ cli.commands للطلبات الخاصة
       └─ Agent.run(user_input)
```

`Agent.shutdown()` يُستدعى في كتلة `finally` في `run.py`. واجهة العرض النهائية موجودة في `run.py::display()`، ولذلك فإن شكل الرد الطرفي ليس مسؤولية `ConversationManager` وحده.

## 3. مسار الطلب الحي

```text
user input
  ↓
Request.from_input()
  ↓
Agent.run()
  ├─ reconcile DialogueMemory sequence with durable archive
  ├─ dialogue_before = DialogueMemory.snapshot()
  ├─ ConversationManager.process(raw_text)
  │    ├─ normalize / semantic signals
  │    ├─ ModeDetector
  │    ├─ IntentParser.parse
  │    ├─ Context resolution and authorized transitions
  │    ├─ saved-session selector when explicitly requested
  │    └─ finalize_route(...) → immutable RouteDecision
  ├─ save dialogue checkpoint when dialogue state changed
  ├─ persist canonical dialogue exchange in ConversationArchive
  └─ update ContextStore / Session / task history as required
```

`IntentParser` و`ModeDetector` يقدمان إشارات تفسيرية. لا ينبغي اعتبار أي منهما مالك التنفيذ. `ConversationManager` هو صاحب القرار النهائي، ويحدد المسار ونطاق الأدلة ونوع المخرج ومالك الاستجابة. `RouteDecision` في `core/contracts.py` يصرح صراحة بأن `ConversationManager` هو المصدر التنفيذي الوحيد للقرار.

## 4. ملكية المسارات الحالية

| المسار | المالك الحي | نطاق الوظيفة | الحد الحامي |
|---|---|---|---|
| `L-SOCIAL` | ConversationManager / local response | التحية والإغلاق والمحادثة الاجتماعية | لا تنفيذ ولا بحث مشروع تلقائي |
| `L-LIVE` | ConversationManager + DialogueMemory/LLM response | الحوار الحالي، تاريخ الحوار، والمتابعة المصرح بها | نطاق أدلة `live_exchanges` أو `user_memory` بحسب القرار |
| `L-SESSION` | ConversationManager يقرر، وOrchestrator/handlers ينفذ العملية المحفوظة | قراءة/استعادة/استئناف جلسة محددة | معرّف أو رقم جلسة صريح، و`SessionRef` |
| `L-FACT` | ConversationManager + knowledge/self-knowledge response | إجابات معرفية أو حقائق عن الوكيل/المشروع | لا يتحول تلقائياً إلى تنفيذ |
| `L-EXEC` | Orchestrator | الطلبات التشغيلية | `RouteDecision` + `PreparedExecutionRequest` + نطاق `work_state` |
| `P-TOOL` | Orchestrator handlers | عمليات الأدوات المعتمدة | عقد الأداة وسياسة الصلاحيات |
| `CLARIFY` | ConversationManager | طلب توضيح عند غياب التفويض أو الهدف | لا تنفيذ ولا استنتاج صامت |
| `DENY` | طبقة القرار/الحواجز | رفض الطلب غير المسموح | نتيجة مرفوضة موثقة |

هذه الملكية هي التصميم المقصود في المسار الحالي، لكن بعض الوحدات القديمة ما زالت موجودة للتوافق. يجب في مرحلة الفجوات التحقق من أن كل استدعاء حي يصل إلى هذه الحدود، لا إلى نسخة legacy موازية.

## 5. حدود العقود

`lab_v4_dev/core/contracts.py` يحتوي على العقود الأساسية التالية:

- `Request`: تمثيل موحد للإدخال الخام مع `request_id` و`source` و`metadata` مجمدة.
- `Context`: حد السياق التشغيلي (`subject`, `version`, `file`, `analysis`).
- `Result` و`Response`: غلافان موحدان فوق النتائج القديمة.
- `SessionRef`: هوية جلسة محفوظة مع رقم اختياري موجب.
- `ContextLock`: قفل سياق لاستمرار المخرجات/الجلسة عبر المتابعات المتوافقة.
- `RouteDecision`: القرار المرجعي المجمد الذي يضم المسار والنية والهدف ونطاق الأدلة ومالك الاستجابة وإذن المزود.
- مجموعات ثابتة للمسارات ونطاقات الجلسات وأنواع المخرجات ونطاقات الأدلة.

يوجد أيضاً تمثيل legacy على هيئة قواميس في أجزاء من النظام. لذلك فالعقد الحالي يعمل كحد انتقالي، وليس كل الحدود الداخلية تستخدم dataclasses حصراً بعد.

## 6. الذاكرة والحوار والجلسات

### 6.1 الذاكرة الدائمة

`MemoryStore` هو الواجهة المالكة أمامية لنظام الذاكرة، ويستخدم قاعدة SQLite واحدة عبر `Database`. يضم:

- `Session` لإحصاءات جلسة التشغيل.
- `TaskHistory` لسجل المهام.
- `Lessons` للدروس.
- `ConversationArchive` للأدلة الحوارية الدائمة والحقائق والمهارات.

`DialogueMemory` في طبقة المحادثة يملك حالة الحوار الحي (`DialogueState`) وسجل التبادلات والمراجع والفروع. يقوم `Agent` بمزامنة رقم التبادل مع الأرشيف الدائم ويحفظ checkpoint عند تغير الحالة.

### 6.2 الجلسات المحفوظة

`memory/session_state.py` يستخدم ملفات JSON تفصيلية وفهرساً مختصراً. الفهرس لا يفترض أن يكون transcript؛ وظيفته البحث والعرض السريع، بينما التفاصيل/الأرشيف مصدر القراءة الفعلية. أرقام الجلسات مواضع مستقرة في الفهرس وليست ترتيباً عابراً لقائمة حديثة.

العمليات المنفصلة حالياً هي:

1. استكشاف وعرض الجلسات الحديثة أثناء الإقلاع.
2. عرض تفاصيل جلسة عند الأمر `session N`.
3. الاستعادة أو الاستئناف عبر مسار صريح يمر بقرار جلسة.

يستعمل الإقلاع `get_recent_sessions()` لعرض نافذة حديثة، ويحتفظ بالفهرس الدائم الأوسع. يجب أن تبقى هذه النافذة وظيفة عرض فقط وألا تغير هوية الجلسة المرجعية.

## 7. السياق

`ContextStore` يحتفظ بسياق قصير الأمد مرتبط بالعمل/التنفيذ، مثل:

- آخر نية وهدف ونتيجة.
- الموضوع والنسخة والملف الحالي.
- تحليل مختصر.
- تاريخ محدود من إدخالات سياق التنفيذ.

أما سياق الحوار ومرجع الجلسة المحفوظة فهما في `DialogueMemory` وقرار الجلسة، وليس من المفترض أن يستبدلهما `ContextStore`. نقطة التدقيق المهمة هي أن `ContextStore` يحتوي حقولاً متجاورة مع سياق الحوار، ولذلك يجب اختبار حدود القراءة والكتابة بينهما عند تحديث النظام.

## 8. مسار التنفيذ التشغيلي

```text
ConversationManager
  ↓ RouteDecision(route=L-EXEC, evidence_scope=work_state)
Orchestrator.handle()
  ├─ يتحقق من route والنية وتطابقها
  ├─ يبني PreparedExecutionRequest
  └─ EventLoop.submit_prepared()
       ├─ يتحقق من نوع الطلب ومن RouteDecision
       ├─ Scheduler
       ├─ health check وBudget
       ├─ Planner.from_actions()
       ├─ PlanExecutionAdapter
       └─ Executor.execute()
```

`EventLoop` لا يقبل النص الخام ولا يعيد تحليل النية. هذا حد مهم يمنع إعادة التفسير بعد القرار. أما `Orchestrator` فما زال يحتوي تنسيقاً وسياسات وتسجيل نتائج، مع وجود `core/orchestrator_handlers/` لمعالجات مهاجرة. يجب قياس ما بقي داخل `Orchestrator` مقابل ما أصبح في handlers قبل أي فصل إضافي.

## 9. الأدوات والأمان والكتابة

المسار المقصود للأدوات والتنفيذ هو:

```text
Tool/intent selection
  → RouteDecision
  → handler / PreparedExecutionRequest
  → permission and policy checks
  → SafePipeline or Executor
  → safe_apply / safe_write
  → snapshot / rollback / audit
  → result validation and persistence
```

`SafePipeline` يضم التحليل، بناء الخطة، أخذ snapshots، التطبيق الآمن، rollback، وتسجيل أحداث التدقيق. توجد أيضاً حواجز في `Executor` و`EventLoop` وطبقات الاسترجاع. هذا يوفر أساساً أمنياً جيداً، لكنه يعني أن سياسة الصلاحيات موزعة على أكثر من حد؛ مرحلة gap analysis يجب أن تحدد نقطة المنح ونقطة التحقق ونقطة التسجيل لكل نوع أداة.

## 10. بوابة النماذج

`llm/gateway.py::ask()` هي نقطة العبور المركزية للمزودين. مسؤولياتها الحالية:

1. فحص الخصوصية وتنقيح النص.
2. رفض الإرسال الخارجي عند وجود سر تقني.
3. رفض الاستدعاء إذا لم يمنح `RouteDecision` إذن المزود.
4. اختيار المزود النشط والبديل المصرح به فقط.
5. تنفيذ المزود عبر `LLMRequest` و`LLMResponse`.
6. تحويل الأخطاء إلى عقد `LLMError` ونتيجة قاموس مستقرة للمستدعين.

لا ينبغي أن تتحول سياسة fallback إلى تبديل صامت بين جميع المزودين. الكود الحالي يقصر السلسلة على المزود النشط والبديل المهيأ صراحة.

## 11. واجهة الجهاز والإقلاع

`BootUI` يملك الجداول والإطارات و`run.py::display()` يملك جزءاً من عرض النتائج بعد كل طلب. واجهة الإقلاع تعرض checks، الجلسات الحديثة، وبطاقات التفاصيل عند الطلب. لذلك فإن أي تحديث شكلي لاحق يجب أن يفحص `BootUI` و`run.py` معاً؛ تعديل أحدهما فقط قد يعيد اختلافات العرض بين الإقلاع والردود.

## 12. نقاط التداخل والمخاطر المرصودة

هذه ليست أحكاماً بإخفاق، بل نقاط يجب اختبارها في المرحلة التالية:

1. **تعدد مسارات النية:** توجد `intent_parser.py` وملفات normalizer/matcher/resolver وطبقات DNI. يلزم إثبات أيها حي في كل نوع طلب، ومنع resolver ثانٍ من تجاوز `RouteDecision`.
2. **تعدد مصادر السياق:** `ContextStore` و`DialogueMemory` و`SessionState` و`MemoryStore` تحمل أنواعاً مختلفة من الحالة. يلزم تثبيت قواعد الإدخال والاسترجاع لكل نوع.
3. **تراكم التوافق القديم:** توجد واجهات compatibility aliases وملفات backup/legacy. يجب عدم حذفها قبل قياس المستدعين الفعليين.
4. **اتساع Orchestrator:** توجد handlers مستقلة، لكن `Orchestrator` ما زال ينسق سياسات وتدفقاً واسعاً؛ يجب تحديد ما يمكن فصله دون تغيير الملكية.
5. **الكتابة خارج المسار المركزي:** توجد مراجع متعددة لـ`safe_write` و`safe_apply`; يلزم تدقيق أن كل كتابة تغيّر حالة المشروع تمر بسياسة موحدة أو موثقة الاستثناء.
6. **البيانات الدائمة المتعددة:** SQLite، JSON session details/index، ملفات cache، وسجلات التدقيق موجودة معاً. يلزم تحديد مصدر الحقيقة لكل كيان وخطة recovery لكل كتابة.
7. **واجهة العرض:** بعض النتائج تُعرض من `run.py` وبعضها من handlers أو BootUI. يلزم فصل عقد النتيجة عن طريقة الطباعة.

## 13. اختبارات تثبيت هذه الخريطة

تم اشتقاق هذه الوثيقة من قراءة المسارات الحية والملفات المشار إليها، وليس من أسماء المجلدات فقط. قبل تنفيذ أي تحديث وظيفي يجب الحفاظ على حزمة القبول الحالية:

```text
PYTHONPATH="$PWD" python3 -m pytest -q --ignore=tests/smoke_test.py
```

والنتيجة المرجعية السابقة لهذا الفرع هي:

```text
1256 passed
```

أي تعديل لاحق يجب أن يضيف اختباراً يثبت حدوداً جديدة أو يصلح فجوة محددة، ثم يعيد تشغيل الاختبارات المرتبطة قبل الدفع.

## 14. ما لم تثبته هذه المرحلة

- لم تُحسم بعد مقارنة التصميم الحالي بالمشاريع المرجعية الخارجية.
- لم تُقرر بعد إزالة أو دمج أي طبقة.
- لم يُقَس استهلاك الذاكرة أثناء محادثة طويلة أو استعادة جلسة كبيرة.
- لم يُثبت بعد أن كل مسار legacy غير مستخدم.
- لم تُجرَ تغييرات على كود التشغيل في هذه المرحلة.

هذه الأسئلة تنتقل إلى `ARCHITECTURE_GAP_ANALYSIS.md` بعد مراجعة المسارات والاختبارات المناسبة.
