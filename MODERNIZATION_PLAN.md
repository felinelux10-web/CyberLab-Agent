# CyberLab-Agent — Modernization Plan

> **الفرع:** `work/FRIENDLY-DIALOGUE-REPAIR-01`
>
> **المرجع:** `CURRENT_ARCHITECTURE.md` و`ARCHITECTURE_GAP_ANALYSIS.md`.
>
> **الهدف:** تحديث المشروع القائم تدريجياً مع الحفاظ على وظائفه الصحيحة، وبأقل تغييرات قابلة للاختبار، دون إعادة بناء النواة أو إدخال اعتماديات ثقيلة.

## 1. مبادئ لا تتغير

1. رسالة واحدة تنتج قرار توجيه واحداً ومالك استجابة واحداً.
2. `ConversationManager` هو المصدر الوحيد لقرار المسار النهائي.
3. `Orchestrator` هو مالك العمليات التشغيلية، ولا ينفذ طلباً بلا `RouteDecision` صالح.
4. `DialogueMemory` تملك الحوار وتاريخه ومراجع الجلسة الحوارية؛ `ContextStore` يملك سياق العمل القصير؛ `SessionState` يملك فهرسة وتفاصيل الجلسات المحفوظة؛ `MemoryStore` يملك الواجهة الدائمة.
5. الملخص والفهرس والـ cache إسقاطات مشتقة؛ المصدر الأصلي للحوار لا يُستبدل بها.
6. لا fallback صامت إلى مشروع أو جلسة أو مزود أوسع من النطاق المصرح به.
7. التنفيذ يمر من policy وcontract وsafety وaudit، والنتيجة لا تُعد نجاحاً قبل تحققها.
8. Python القياسي وSQLite وعملية واحدة هي الافتراضات؛ أي اعتماد جديد يحتاج مبرراً واختباراً وقياساً على الهاتف.

## 2. التصميم المستهدف

```text
run.py / CLI
  ↓
Agent lifecycle
  ↓
Request boundary
  ↓
ConversationManager
  ├─ semantic interpretation
  ├─ explicit session/context resolution
  ├─ one immutable RouteDecision
  └─ one response owner
       ├─ local dialogue/social owner
       ├─ knowledge/evidence owner
       ├─ session owner
       └─ Orchestrator (operational owner)
              ↓
         policy + tool contract
              ↓
         PreparedExecutionRequest
              ↓
         EventLoop / Planner / Executor
              ↓
         validation + audit + persistence
```

حلقة الدور الجديدة، إن لزم تثبيتها، تكون طبقة دورة خفيفة حول المسار القائم وليست ConversationManager ثانية:

```text
accepted → running → waiting_for_model/tool_pending
                         ├─ running (next bounded turn)
                         ├─ idle/completed
                         ├─ aborted
                         └─ error
```

كل انتقال يحمل `request_id` و`session_id` و`exchange_id` عند توفرها. لا تعاد قراءة النص الخام لإصدار قرار جديد داخل التنفيذ.

## 3. العقود المستهدفة

### 3.1 RequestContext

يمثل سياق الطلب لا الذاكرة العامة. الحقول الدنيا:

- `request_id`
- `session_id` أو نطاق جلسة صريح
- `project_scope`
- `channel/source`
- `route_decision_id` أو مرجع قرار غير قابل للتغيير
- `permission_profile`
- `created_at` أو علامة زمنية monotonic مناسبة للتشخيص

يُمرر صراحة إلى handler/tool. لا تُخزن هذه القيم على كائن أداة مشترك ولا على متغير عالمي.

### 3.2 RouteDecision

يبقى العقد الحالي هو العقد المرجعي. أي توسيع يجب أن يكون backward-compatible ويضيف metadata تشخيصية، لا حقلاً يسمح لطبقة لاحقة بتغيير `route`, `intent`, `evidence_scope`, `owner` أو `provider_allowed`.

### 3.3 ToolContract

التعريف الخفيف المقترح:

```text
name
input_schema
risk_level
allowed_scopes
prepare(request_context, arguments)
execute(prepared_request)
validate_result(result)
```

التحقق من الاسم والمدخلات والسياسة يسبق أي side effect. النتيجة يجب أن تكون JSON-like، والفشل يجب أن يحمل `code` و`message` آمناً ومرجع الطلب.

### 3.4 DialogueTurn / LifecycleEvent

لا يُضاف هذا العقد قبل إثبات الحاجة من الاختبارات. عند إضافته يجب أن يصف:

```text
request_id, session_id, exchange_id, phase, status,
owner, started_at, finished_at, error_code, metadata
```

ولا يُسمح بتخزين prompt سري أو token داخل event عام.

## 4. خطة التنفيذ المرحلية

### المرحلة A — تثبيت مواصفة الاختبارات والحدود

**النطاق:** اختبارات تعاقدية فقط، دون تغيير سلوك ناجح.

**الاختبارات:**

- `ConversationManager` يصدر قراراً واحداً.
- `Orchestrator` يرفض غياب القرار أو mismatch.
- `EventLoop` يرفض النص الخام ويقبل الطلب المجهز المصرح فقط.
- route وintent وevidence scope لا تتغير downstream.

**معيار الدفع:** كل الاختبارات الجديدة والمرجعية ناجحة، commit مستقل.

### المرحلة B — عقد دورة الدور

**النطاق:** إضافة حالة/حدث خفيف فقط إذا كان المسار الحالي يحتاجه؛ لا إعادة كتابة الحلقة.

**السلوك:**

- حد تكرار ووقت قابلان للضبط.
- إلغاء تعاوني.
- خاتمة صريحة عند النجاح أو الإلغاء أو الخطأ أو نفاد الميزانية.
- لا صلاحيات إضافية عند fallback.

**الاختبارات:** انتقالات صحيحة، انتقالات ممنوعة، cancel أثناء انتظار المزود/الأداة، وحدود التكرار.

### المرحلة C — نطاق الطلب والسياق

**النطاق:** توحيد request/session/project scope على حدود الطلب والـ handler، مع الحفاظ على مالكي الحالة الحاليين.

**السلوك:** لا يرث الطلب جلسة قديمة من تشابه نصي، ولا يتحول `ContextStore` إلى تاريخ حوار، ولا يتحول saved-session report إلى تنفيذ تلقائي.

**الاختبارات:** طلبان متداخلان، استعادة جلسة محددة، متابعة موضوع حي، وفشل scope غير الصريح.

### المرحلة D — عقد الأدوات والسياسة

**النطاق:** تغليف أداة واحدة أو مجموعة صغيرة من الأدوات الحالية بعقد موحد، دون نقل كل handlers دفعة واحدة.

**السلوك:** register/get/prepare/execute، تحقق schema، policy view، restricted default، نتيجة قابلة للتسلسل، وتدقيق.

**الاختبارات:** invalid args، unknown tool، cross-session leakage، policy denial، result validation، side-effect guard.

### المرحلة E — مصدر الحقيقة والاستمرارية

**النطاق:** خريطة كتابة قابلة للتحقق، ثم إصلاح موضعي فقط لمسار يثبت أنه يكتب إلى مصدرين متعارضين.

**السلوك:** SQLite/ConversationArchive أو تفاصيل الجلسة هي المصدر المحدد لكل كيان؛ الفهرس وcache قابلان لإعادة البناء؛ تكرار request لا يضاعف الحدث.

**الاختبارات:** crash/rollback، restart/resume، index recovery، idempotency، integrity check.

### المرحلة F — الأحداث والأخطاء والخصوصية

**النطاق:** تصنيف النتائج وربطها بمعرفات، دون تغيير نصوص الردود الصحيحة بلا ضرورة.

**السلوك:** فصل provider error وtool error وpolicy denial وabort وcompleted، وتنقية الأسرار من audit/display.

**الاختبارات:** correlation، redaction، provider timeout، tool failure، abort لا يساوي success.

### المرحلة G — القياس والتحسين

**النطاق:** أدوات قياس محلية لا تغيّر المعمارية.

**القياسات:** peak RSS، مدة boot، مدة استعادة جلسة صغيرة وكبيرة، نمو SQLite/cache/log، وسلوك محادثة طويلة.

**القرار:** لا إضافة vector store أو خدمة خلفية إلا إذا أثبت القياس مشكلة لا يحلها التخزين المحلي البسيط.

## 5. سياسة التعديل والدفع

- كل مرحلة تغيّر مجموعة محددة من الملفات فقط.
- قبل التعديل: `git status` وHEAD المحلي والبعيد.
- بعد التعديل: اختبار خاص بالمرحلة، ثم اختبارات القبول، ثم `git diff --check`.
- لا يُضاف `execution_audit.json` أو `archives/` إلى commit.
- بعد نجاح الاختبارات: commit برسالة تصف المرحلة ثم push إلى `work/FRIENDLY-DIALOGUE-REPAIR-01`.
- بعد الدفع: يجب أن يتطابق `git rev-parse HEAD` مع `git rev-parse origin/work/FRIENDLY-DIALOGUE-REPAIR-01`.
- لا يبدأ تعديل المرحلة التالية قبل تثبيت commit المرحلة السابقة.

## 6. معايير التراجع

يُوقف المسار ويُراجع التصميم إذا حدث واحد من الآتي:

- تغير سلوك قبول الحوار أو استعادة الجلسات دون اختبار يثبت السبب.
- أصبح المسار يحتاج إعادة parsing بعد إصدار `RouteDecision`.
- زادت صلاحيات أداة أو نطاقها بسبب fallback غير مقصود.
- صار الملخص أو الفهرس مصدراً وحيداً للحوار الأصلي.
- زاد استهلاك الذاكرة أو زمن الإقلاع بشكل غير مبرر على Termux.
- فشل اختبار قديم بسبب تغيير contract غير موثق.

## 7. ترتيب البدء العملي

بعد دفع هذه الوثيقة، يبدأ التنفيذ من **المرحلة A** باختبارات حدود صغيرة. إذا لم تكشف الاختبارات فجوة تنفيذية، لا نضيف كوداً لمجرد إكمال قائمة معمارية. وإذا كشفت فجوة، تُصلح بأصغر رقعة، ثم تُدفع وحدها قبل متابعة المرحلة B.

## 8. معيار النتيجة النهائية

يُعد التحديث ناجحاً عندما يستطيع النظام إثبات الآتي بالاختبارات والتشخيص:

- كل طلب له قرار ومالك واضحان.
- لا تختلط الجلسة الحية بالمحفوظة أو الذاكرة بملفات المشروع.
- الأدوات لا تعمل خارج policy أو scope.
- الاستعادة لا تعتمد على transcript ثابت أو index مشتق وحده.
- الأعطال والإلغاء لا يفسدان الحالة ولا يظهران كنجاح.
- التخزين والاسترجاع قابلان للفحص وإعادة البناء ضمن موارد الهاتف.
- كل مجموعة تغييرات قابلة للتراجع لأن commit والاختبارات موثقان.
