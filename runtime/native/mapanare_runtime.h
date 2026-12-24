/**
 * mapanare_runtime.h — Native agent runtime for Mapanare (Phase 4.3)
 *
 * Provides:
 *   - Lock-free SPSC ring buffer for message queues
 *   - Thread pool with one thread per physical core
 *   - Atomic backpressure counters
 *   - Agent scheduler with lifecycle management (called via FFI)
 */

#ifndef MAPANARE_RUNTIME_H
#define MAPANARE_RUNTIME_H

#include <stdint.h>
#include <stddef.h>
#include "mapanare_platform.h"
#include "mapanare_core.h"

/* -----------------------------------------------------------------------
 * Platform abstractions
 * ----------------------------------------------------------------------- */

#ifdef _WIN32
  #define MAPANARE_EXPORT __declspec(dllexport)
  #include <windows.h>
  typedef HANDLE            mapanare_thread_t;
  typedef CRITICAL_SECTION  mapanare_mutex_t;
  typedef HANDLE            mapanare_semaphore_t;
  typedef HANDLE            mapanare_event_t;
#else
  #define MAPANARE_EXPORT __attribute__((visibility("default")))
  #include <pthread.h>
  #if defined(__APPLE__)
    #include <dispatch/dispatch.h>
    typedef dispatch_semaphore_t  mapanare_semaphore_t;
  #else
    #include <semaphore.h>
    typedef sem_t                 mapanare_semaphore_t;
  #endif
  typedef pthread_t         mapanare_thread_t;
  typedef pthread_mutex_t   mapanare_mutex_t;
  typedef struct { pthread_mutex_t m; pthread_cond_t c; int flag; } mapanare_event_t;
#endif

typedef int32_t   mapanare_atomic_i32;
typedef int64_t   mapanare_atomic_i64;

/* -----------------------------------------------------------------------
 * Cache line size for padding
 * ----------------------------------------------------------------------- */

#define MAPANARE_CACHE_LINE 64

/* -----------------------------------------------------------------------
 * 1. Lock-free SPSC ring buffer
 *
 * Single-producer, single-consumer ring buffer using power-of-two sizing
 * and atomic head/tail indices.  Stores opaque void* message pointers.
 * ----------------------------------------------------------------------- */

typedef struct mapanare_ring_buffer {
    void**           slots;      /* heap-allocated slot array         */
    uint32_t         capacity;   /* always a power of two             */
    uint32_t         mask;       /* capacity - 1 for fast modulo      */
    char             _pad0[MAPANARE_CACHE_LINE - sizeof(void*) - 2*sizeof(uint32_t)];
    mapanare_atomic_i64  head;       /* write index (producer)            */
    char             _pad1[MAPANARE_CACHE_LINE - sizeof(mapanare_atomic_i64)];
    mapanare_atomic_i64  tail;       /* read index  (consumer)            */
    char             _pad2[MAPANARE_CACHE_LINE - sizeof(mapanare_atomic_i64)];
} mapanare_ring_buffer_t;

/** Create a ring buffer with at least `min_capacity` slots (rounded up to power of 2). */
MAPANARE_EXPORT int  mapanare_ring_create(mapanare_ring_buffer_t *rb, uint32_t min_capacity);

/** Destroy a ring buffer (frees slot array). */
MAPANARE_EXPORT void mapanare_ring_destroy(mapanare_ring_buffer_t *rb);

/** Try to push a message.  Returns 0 on success, -1 if full. */
MAPANARE_EXPORT int  mapanare_ring_push(mapanare_ring_buffer_t *rb, void *msg);

/** Try to pop a message.  Returns 0 on success (msg stored in *out), -1 if empty. */
MAPANARE_EXPORT int  mapanare_ring_pop(mapanare_ring_buffer_t *rb, void **out);

/** Current number of items in the buffer. */
MAPANARE_EXPORT uint32_t mapanare_ring_size(mapanare_ring_buffer_t *rb);

/** Capacity of the ring buffer. */
MAPANARE_EXPORT uint32_t mapanare_ring_capacity(mapanare_ring_buffer_t *rb);

/** Returns 1 if full, 0 otherwise. */
MAPANARE_EXPORT int  mapanare_ring_is_full(mapanare_ring_buffer_t *rb);

/** Returns 1 if empty, 0 otherwise. */
MAPANARE_EXPORT int  mapanare_ring_is_empty(mapanare_ring_buffer_t *rb);

/* -----------------------------------------------------------------------
 * 2. Thread pool — one worker thread per physical core
 * ----------------------------------------------------------------------- */

/** Signature for work items submitted to the pool. */
typedef void (*mapanare_work_fn)(void *arg);

typedef struct mapanare_work_item {
    mapanare_work_fn  fn;
    void         *arg;
} mapanare_work_item_t;

typedef struct mapanare_thread_pool {
    mapanare_thread_t  *threads;         /* worker thread handles            */
    uint32_t        thread_count;    /* number of workers                */
    mapanare_ring_buffer_t work_queue;   /* ring buffer of work items        */
    mapanare_mutex_t       queue_lock;   /* protects work_queue (SPSC→MPSC) */
    mapanare_semaphore_t   work_ready;   /* signalled when work is available */
    mapanare_atomic_i32    running;      /* 1 = pool active, 0 = shutting down */
} mapanare_thread_pool_t;

/** Create a thread pool.  If `num_threads == 0`, auto-detect core count. */
MAPANARE_EXPORT int  mapanare_pool_create(mapanare_thread_pool_t *pool, uint32_t num_threads);

/** Destroy the pool, joining all threads. */
MAPANARE_EXPORT void mapanare_pool_destroy(mapanare_thread_pool_t *pool);

/** Submit a work item.  Returns 0 on success, -1 if the queue is full. */
MAPANARE_EXPORT int  mapanare_pool_submit(mapanare_thread_pool_t *pool, mapanare_work_fn fn, void *arg);

/** Number of worker threads. */
MAPANARE_EXPORT uint32_t mapanare_pool_thread_count(mapanare_thread_pool_t *pool);

/* -----------------------------------------------------------------------
 * 3. Backpressure — atomic counters
 * ----------------------------------------------------------------------- */

typedef struct mapanare_backpressure {
    mapanare_atomic_i64  pending;        /* messages waiting to be processed */
    mapanare_atomic_i64  capacity;       /* max before signalling overload   */
    mapanare_atomic_i32  overloaded;     /* 1 = overloaded, 0 = ok           */
} mapanare_backpressure_t;

/** Initialise a backpressure tracker with the given capacity. */
MAPANARE_EXPORT void mapanare_bp_init(mapanare_backpressure_t *bp, int64_t capacity);

/** Record a new pending message.  Sets overloaded flag if pending >= capacity. */
MAPANARE_EXPORT void mapanare_bp_increment(mapanare_backpressure_t *bp);

/** Record a processed message.  Clears overloaded flag if pending < capacity. */
MAPANARE_EXPORT void mapanare_bp_decrement(mapanare_backpressure_t *bp);

/** Current pending count. */
MAPANARE_EXPORT int64_t mapanare_bp_pending(mapanare_backpressure_t *bp);

/** Returns 1 if overloaded, 0 otherwise. */
MAPANARE_EXPORT int  mapanare_bp_is_overloaded(mapanare_backpressure_t *bp);

/** Current pressure as a fraction 0.0–1.0. */
MAPANARE_EXPORT double mapanare_bp_pressure(mapanare_backpressure_t *bp);

/* -----------------------------------------------------------------------
 * 4. Agent scheduler
 * ----------------------------------------------------------------------- */

/** Agent lifecycle states (mirrors Python AgentState). */
typedef enum {
    MAPANARE_AGENT_IDLE    = 0,
    MAPANARE_AGENT_RUNNING = 1,
    MAPANARE_AGENT_PAUSED  = 2,
    MAPANARE_AGENT_STOPPED = 3,
    MAPANARE_AGENT_FAILED  = 4,
} mapanare_agent_state_t;

/** Restart policy. */
typedef enum {
    MAPANARE_RESTART_STOP    = 0,
    MAPANARE_RESTART_RESTART = 1,
} mapanare_restart_policy_t;

/** v5.42.0 As.4: structured exit-reason kinds. Mirrors the
 * stdlib/agent/supervisor.mn ExitReason enum. */
typedef enum {
    MAPANARE_EXIT_NORMAL   = 0,
    MAPANARE_EXIT_SHUTDOWN = 1,
    MAPANARE_EXIT_KILLED   = 2,
    MAPANARE_EXIT_CRASHED  = 3,
} mapanare_exit_reason_kind_t;

#define MAPANARE_EXIT_REASON_MAX 256

/** Message handler callback.  Return 0 on success, non-zero on error. */
typedef int (*mapanare_handler_fn)(void *agent_data, void *msg, void **out_msg);

/** Lifecycle callbacks. */
typedef void (*mapanare_lifecycle_fn)(void *agent_data);

/* Forward declaration so the on_exit callback typedef can name it
 * before the full struct definition appears below. */
struct mapanare_agent;

/** v5.42.0 As.6: child-exit callback. Invoked from the dying agent's
 * worker thread immediately after the FAILED state store, before the
 * worker exits. The callback runs while the child agent's pointer is
 * still valid; the supervisor side is expected to:
 *   1. Read child->id and the exit reason via
 *      mapanare_agent_get_exit_reason(child, ...).
 *   2. Build a Mapanare-side ChildExited{id, kind, reason} message.
 *   3. Post it to the parent supervisor's inbox via
 *      mapanare_agent_send().
 * The callback MUST NOT call mapanare_agent_stop / destroy on the
 * child — the child's worker thread is mid-shutdown. */
typedef void (*mapanare_on_exit_fn)(struct mapanare_agent *child,
                                     void *cb_data);

typedef struct mapanare_agent {
    /* Identity */
    uint64_t             id;
    char                 name[64];

    /* State */
    mapanare_atomic_i32      state;            /* mapanare_agent_state_t */
    mapanare_atomic_i32      paused;           /* 1 = paused */

    /* Message queues */
    mapanare_ring_buffer_t   inbox;            /* incoming messages   */
    mapanare_ring_buffer_t   outbox;           /* outgoing messages   */
    /* v4.28.0: the ring itself is SPSC but ``mapanare_agent_send`` is
     * called from any thread that has a handle to the agent, so the
     * producer side is MPSC in practice (v4.26.0 panel: Viper H5).
     * ``inbox_producer_lock`` serializes the producer side so no two
     * senders race on ``head`` / slot writes. The thread pool's
     * ``queue_lock`` already follows the same SPSC→MPSC-via-mutex pattern
     * (see ``mapanare_thread_pool_t``). A bounded-MPSC structure (Vyukov)
     * is the future perf improvement; for v4.28.0 correctness is what
     * the panel asked for. */
    mapanare_mutex_t         inbox_producer_lock;
    mapanare_backpressure_t  bp;               /* backpressure for inbox */
    mapanare_semaphore_t     inbox_ready;      /* signalled on inbox push  */
    mapanare_semaphore_t     outbox_ready;     /* signalled on outbox push */

    /* Handler */
    mapanare_handler_fn      handler;          /* user message handler   */
    void                *agent_data;       /* opaque user data       */

    /* Lifecycle callbacks */
    mapanare_lifecycle_fn    on_init;
    mapanare_lifecycle_fn    on_stop;
    mapanare_lifecycle_fn    on_pause;
    mapanare_lifecycle_fn    on_resume;

    /* Supervision */
    mapanare_restart_policy_t restart_policy;
    int32_t              max_restarts;
    int32_t              restart_count;

    /* Metrics */
    mapanare_atomic_i64      messages_processed;
    mapanare_atomic_i64      total_latency_us;  /* microseconds */

    /* Internal */
    mapanare_thread_t        thread;
    mapanare_atomic_i32      running;           /* internal run flag */
    /* v4.137.0 (Ch.1): track whether the worker thread must still be
     * joined. Set to 1 by spawn() on success; claimed (1 → 0) by the
     * first caller of stop() or destroy(). Ensures destroy() joins
     * before freeing rings/semaphores even when stop() was skipped,
     * and never double-joins when stop() was already called. */
    mapanare_atomic_i32      needs_join;

    /* Defaults to free for queued heap messages. NULL leaves ownership
     * with the caller, e.g. for opaque integer tokens. */
    void (*message_dtor)(void *msg);

    /* v5.42.0 As.6: supervision hooks. APPEND-ONLY — old binaries
     * built against the v5.41.0 runtime keep working because
     * mapanare_agent_new uses calloc(); zero-init on these fields
     * means "no parent; don't notify; no exit reason captured" which
     * is the pre-v5.42.0 behaviour. */
    struct mapanare_agent     *parent;          /* nullable */
    mapanare_on_exit_fn        on_exit;         /* nullable */
    void                      *on_exit_cb_data; /* opaque */
    mapanare_atomic_i32        last_exit_kind;  /* mapanare_exit_reason_kind_t */
    /* last_exit_reason is written by mapanare_agent_set_exit_reason
     * (called from the agent's own handler before returning rc != 0)
     * and read by mapanare_agent_get_exit_reason after FAILED. The
     * write/read happen on different threads but the on_exit callback
     * is invoked AFTER the FAILED state store and AFTER any handler
     * has finished, so the write happens-before the read via the
     * atomic state-store release. No mutex needed. */
    char                       last_exit_reason[MAPANARE_EXIT_REASON_MAX];
} mapanare_agent_t;

/** Initialise an agent.  Does NOT start it — call mapanare_agent_spawn(). */
MAPANARE_EXPORT int  mapanare_agent_init(mapanare_agent_t *agent, const char *name,
                                  mapanare_handler_fn handler, void *agent_data,
                                  uint32_t inbox_cap, uint32_t outbox_cap);

/** Override the default free() for discarded messages after init and before
 *  spawn. Pass NULL for caller-owned messages. */
MAPANARE_EXPORT void mapanare_agent_set_message_dtor(mapanare_agent_t *agent,
                                                    void (*dtor)(void *));

/** Spawn (start) the agent on its own thread.  Returns 0 on success. */
MAPANARE_EXPORT int  mapanare_agent_spawn(mapanare_agent_t *agent);

/** Send a message to the agent's inbox.  Returns 0 on success, -1 if full. */
MAPANARE_EXPORT int  mapanare_agent_send(mapanare_agent_t *agent, void *msg);

/** Receive from the agent's outbox.  Returns 0 on success, -1 if empty. */
MAPANARE_EXPORT int  mapanare_agent_recv(mapanare_agent_t *agent, void **out);

/** Pause the agent (it stops processing until resumed). */
MAPANARE_EXPORT void mapanare_agent_pause(mapanare_agent_t *agent);

/** Resume a paused agent. */
MAPANARE_EXPORT void mapanare_agent_resume(mapanare_agent_t *agent);

/** Stop the agent and join its thread. */
MAPANARE_EXPORT void mapanare_agent_stop(mapanare_agent_t *agent);

/** Get current agent state. */
MAPANARE_EXPORT mapanare_agent_state_t mapanare_agent_get_state(mapanare_agent_t *agent);

/** Get messages processed count. */
MAPANARE_EXPORT int64_t mapanare_agent_messages_processed(mapanare_agent_t *agent);

/** Get average latency in microseconds. */
MAPANARE_EXPORT double mapanare_agent_avg_latency_us(mapanare_agent_t *agent);

/** Clean up agent resources (call after stop). */
MAPANARE_EXPORT void mapanare_agent_destroy(mapanare_agent_t *agent);

/** Allocate, init and return a new heap-allocated agent. Returns NULL on failure. */
MAPANARE_EXPORT mapanare_agent_t *mapanare_agent_new(const char *name,
                                                      mapanare_handler_fn handler,
                                                      void *agent_data,
                                                      uint32_t inbox_cap,
                                                      uint32_t outbox_cap);

/** Blocking receive from agent's outbox. Waits until message available or agent stopped.
 *  Returns 0 on success, -1 if agent stopped with no more messages. */
MAPANARE_EXPORT int mapanare_agent_recv_blocking(mapanare_agent_t *agent, void **out);

/* Typed compiler workers. A callback borrows the input and replaces it with
 * its result. Widths are bytes for scalars, -1 for an owned MnString. */
typedef void (*mapanare_worker_fn)(void *slot);
MAPANARE_EXPORT mapanare_agent_t *mapanare_agent_new_worker(mapanare_worker_fn handler,
                                                           int64_t result_size);
MAPANARE_EXPORT void mapanare_agent_spawn_worker(mapanare_agent_t *agent);
MAPANARE_EXPORT void mapanare_agent_send_copy(mapanare_agent_t *agent,
                                             const void *value, int64_t size);
MAPANARE_EXPORT void mapanare_agent_recv_blocking_copy(mapanare_agent_t *agent,
                                                       void *dest, int64_t size);
MAPANARE_EXPORT void mapanare_agent_close(mapanare_agent_t *agent);

/** Set the restart policy for an agent. Must be called before spawn. */
MAPANARE_EXPORT void mapanare_agent_set_restart_policy(mapanare_agent_t *agent,
                                                        mapanare_restart_policy_t policy,
                                                        int32_t max_restarts);

/* -----------------------------------------------------------------------
 * v5.42.0 As.6 — supervision hooks
 *
 * These four helpers are the C-runtime substrate for the
 * stdlib/agent/supervisor.mn library. They are append-only — calling
 * none of them preserves pre-v5.42.0 behaviour exactly.
 * ----------------------------------------------------------------------- */

/** Register the supervisor pointer for a child agent. Pass NULL to
 * detach. The supervisor field is purely informational from the
 * runtime's perspective — the actual notification is via on_exit. */
MAPANARE_EXPORT void mapanare_agent_set_parent(mapanare_agent_t *child,
                                                mapanare_agent_t *parent);

/** Register a callback invoked when the child agent transitions to
 * FAILED. The callback runs on the dying child's worker thread,
 * BEFORE the thread exits, so cb_data must be valid for the lifetime
 * of the agent. Pass NULL to clear. */
MAPANARE_EXPORT void mapanare_agent_set_on_exit(mapanare_agent_t *child,
                                                 mapanare_on_exit_fn on_exit,
                                                 void *cb_data);

/** Handler-side helper: store a structured exit-reason payload on the
 * agent. Intended to be called from inside a handler immediately
 * before returning a non-zero rc. The reason string is truncated to
 * MAPANARE_EXIT_REASON_MAX-1 bytes. Safe to call from any thread (the
 * happens-before edge to the on_exit reader is the FAILED state
 * store; see the field-level note in mapanare_agent_t). */
MAPANARE_EXPORT void mapanare_agent_set_exit_reason(mapanare_agent_t *self,
                                                     mapanare_exit_reason_kind_t kind,
                                                     const char *reason);

/** Read back the structured exit reason. kind_out and reason_out may
 * be NULL. reason_out is a stable copy into a caller-owned buffer
 * (capacity MAPANARE_EXIT_REASON_MAX bytes). */
MAPANARE_EXPORT void mapanare_agent_get_exit_reason(mapanare_agent_t *child,
                                                     mapanare_exit_reason_kind_t *kind_out,
                                                     char *reason_out);

/* -----------------------------------------------------------------------
 * Agent registry — track agents by name
 * ----------------------------------------------------------------------- */

#define MAPANARE_MAX_AGENTS 256

typedef struct mapanare_agent_registry {
    mapanare_agent_t *agents[MAPANARE_MAX_AGENTS];
    uint32_t      count;
    mapanare_mutex_t  lock;
} mapanare_agent_registry_t;

/** Initialise the global registry. */
MAPANARE_EXPORT void mapanare_registry_init(mapanare_agent_registry_t *reg);

/** Register an agent.  Returns 0 on success, -1 if full. */
MAPANARE_EXPORT int  mapanare_registry_add(mapanare_agent_registry_t *reg, mapanare_agent_t *agent);

/** Look up an agent by name.  Returns NULL if not found. */
MAPANARE_EXPORT mapanare_agent_t *mapanare_registry_find(mapanare_agent_registry_t *reg, const char *name);

/** Remove an agent by name.  Returns 0 on success. */
MAPANARE_EXPORT int  mapanare_registry_remove(mapanare_agent_registry_t *reg, const char *name);

/** Stop all agents in the registry. */
MAPANARE_EXPORT void mapanare_registry_stop_all(mapanare_agent_registry_t *reg);

/** Number of registered agents. */
MAPANARE_EXPORT uint32_t mapanare_registry_count(mapanare_agent_registry_t *reg);

/** Destroy the registry (does NOT stop agents). */
MAPANARE_EXPORT void mapanare_registry_destroy(mapanare_agent_registry_t *reg);

/* -----------------------------------------------------------------------
 * 5. Tensor operations (Phase 5.1)
 * ----------------------------------------------------------------------- */

/** Tensor struct — contiguous row-major storage.
 *
 * v5.45.0 Ts.2.A append-only extension: refcount + is_view + parent.
 * Pre-v5.45.0 layout (offsets 0..32) is preserved exactly. Existing
 * field-by-field consumers see no behavior change. New fields are
 * initialized by mapanare_tensor_alloc (refcount=1, is_view=0,
 * parent=NULL). Direct malloc sites (gpu_builtins.c borrow tensors)
 * zero-init before field-by-field setup to avoid uninitialized reads.
 */
typedef struct mapanare_tensor {
    void    *data;       /* offset  0 — pointer to element buffer        */
    int64_t  ndim;       /* offset  8 — number of dimensions             */
    int64_t *shape;      /* offset 16 — heap-allocated shape array       */
    int64_t  size;       /* offset 24 — total element count              */
    int64_t  elem_size;  /* offset 32 — bytes per element                */
    /* v5.45.0 Ts.2.A — refcount aliasing for views.                     */
    int64_t  refcount;   /* offset 40 — 1 on alloc; bumped by views      */
    uint8_t  is_view;    /* offset 48 — 0 = owns data; 1 = view          */
    uint8_t  _pad[7];    /* offset 49..55 — alignment padding            */
    struct mapanare_tensor *parent; /* offset 56 — root parent if view   */
} mapanare_tensor_t;

/** Allocate a tensor with the given shape and element size. Data is zeroed. */
MAPANARE_EXPORT mapanare_tensor_t *mapanare_tensor_alloc(
    int64_t ndim, const int64_t *shape, int64_t elem_size);

/** Free a tensor (data + shape + struct). */
MAPANARE_EXPORT void mapanare_tensor_free(mapanare_tensor_t *t);

/** Check if two tensors have the same shape.  Returns 1 if equal. */
MAPANARE_EXPORT int mapanare_tensor_shape_eq(
    const mapanare_tensor_t *a, const mapanare_tensor_t *b);

/** Element-wise add (float64).  Returns new tensor; caller must free. */
MAPANARE_EXPORT mapanare_tensor_t *mapanare_tensor_add_f64(
    const mapanare_tensor_t *a, const mapanare_tensor_t *b);

/** Element-wise subtract (float64). */
MAPANARE_EXPORT mapanare_tensor_t *mapanare_tensor_sub_f64(
    const mapanare_tensor_t *a, const mapanare_tensor_t *b);

/** Element-wise multiply (float64). */
MAPANARE_EXPORT mapanare_tensor_t *mapanare_tensor_mul_f64(
    const mapanare_tensor_t *a, const mapanare_tensor_t *b);

/** Element-wise divide (float64). */
MAPANARE_EXPORT mapanare_tensor_t *mapanare_tensor_div_f64(
    const mapanare_tensor_t *a, const mapanare_tensor_t *b);

/** Matrix multiply (float64): (M,K) @ (K,N) → (M,N).
 *  Uses cache-friendly i-k-j loop order for SIMD auto-vectorization. */
MAPANARE_EXPORT mapanare_tensor_t *mapanare_tensor_matmul_f64(
    const mapanare_tensor_t *a, const mapanare_tensor_t *b);

/* -----------------------------------------------------------------------
 * 6. GPU Backend (Phase 5.2)
 * ----------------------------------------------------------------------- */

/** Device kind enum for GPU dispatch. */
typedef enum {
    MAPANARE_DEVICE_CPU    = 0,
    MAPANARE_DEVICE_CUDA   = 1,
    MAPANARE_DEVICE_METAL  = 2,
    MAPANARE_DEVICE_VULKAN = 3
} mapanare_device_kind_t;

/** GPU device info struct. */
typedef struct mapanare_gpu_device {
    mapanare_device_kind_t kind;
    char                   name[256];
    int                    index;
    int64_t                memory_bytes;
    char                   driver_version[64];
} mapanare_gpu_device_t;

/** GPU detection result. */
typedef struct mapanare_gpu_detection {
    mapanare_gpu_device_t *devices;
    int                    device_count;
    int                    cuda_available;
    int                    metal_available;
    int                    vulkan_available;
} mapanare_gpu_detection_t;

/** Auto-detect all available GPU devices. Caller must free result with
 *  mapanare_gpu_detection_free(). */
MAPANARE_EXPORT mapanare_gpu_detection_t *mapanare_detect_gpus(void);

/** Free a GPU detection result. */
MAPANARE_EXPORT void mapanare_gpu_detection_free(mapanare_gpu_detection_t *det);

/** Dispatch tensor add to the specified device backend. Falls back to CPU. */
MAPANARE_EXPORT mapanare_tensor_t *mapanare_tensor_add_dispatch(
    const mapanare_tensor_t *a, const mapanare_tensor_t *b,
    mapanare_device_kind_t device);

/** Dispatch tensor sub to the specified device backend. */
MAPANARE_EXPORT mapanare_tensor_t *mapanare_tensor_sub_dispatch(
    const mapanare_tensor_t *a, const mapanare_tensor_t *b,
    mapanare_device_kind_t device);

/** Dispatch tensor mul to the specified device backend. */
MAPANARE_EXPORT mapanare_tensor_t *mapanare_tensor_mul_dispatch(
    const mapanare_tensor_t *a, const mapanare_tensor_t *b,
    mapanare_device_kind_t device);

/** Dispatch tensor div to the specified device backend. */
MAPANARE_EXPORT mapanare_tensor_t *mapanare_tensor_div_dispatch(
    const mapanare_tensor_t *a, const mapanare_tensor_t *b,
    mapanare_device_kind_t device);

/** Dispatch matmul to the specified device backend. */
MAPANARE_EXPORT mapanare_tensor_t *mapanare_tensor_matmul_dispatch(
    const mapanare_tensor_t *a, const mapanare_tensor_t *b,
    mapanare_device_kind_t device);

/* -----------------------------------------------------------------------
 * 7. Graceful Shutdown — SIGTERM/SIGINT handling
 *
 * Installs signal handlers that stop all registered agents on SIGTERM
 * or SIGINT, then re-raise the signal for default disposition.
 * Call mapanare_shutdown_init() once at program start with the registry
 * that should be drained on signal.
 * ----------------------------------------------------------------------- */

/** Install SIGTERM/SIGINT handlers that will gracefully stop all agents
 *  in the given registry. Call once at startup. */
MAPANARE_EXPORT void mapanare_shutdown_init(mapanare_agent_registry_t *reg);

/** Check if a shutdown signal has been received. Returns 1 if so.
 *  On first call after signal, automatically drains (stops) all registered agents. */
MAPANARE_EXPORT int mapanare_shutdown_requested(void);

/** Drain shutdown: stop all registered agents and re-raise the signal
 *  with default disposition. Safe to call from non-signal context.
 *  Idempotent — only drains once. */
MAPANARE_EXPORT void mapanare_shutdown_drain(void);

/* -----------------------------------------------------------------------
 * 8. Trace hooks — observability for native agent operations
 *
 * Trace hooks are function pointers called on agent lifecycle events.
 * Set them to route events to an external tracing system (OTLP, logging, etc.).
 * All hooks default to NULL (no-op). Thread-safe: hooks are read atomically.
 * ----------------------------------------------------------------------- */

/** Trace event kinds for agent operations. */
typedef enum {
    MAPANARE_TRACE_SPAWN   = 0,
    MAPANARE_TRACE_SEND    = 1,
    MAPANARE_TRACE_RECV    = 2,
    MAPANARE_TRACE_HANDLE  = 3,
    MAPANARE_TRACE_STOP    = 4,
    MAPANARE_TRACE_PAUSE   = 5,
    MAPANARE_TRACE_RESUME  = 6,
    MAPANARE_TRACE_ERROR   = 7,
} mapanare_trace_event_t;

/** Trace hook callback signature.
 *  @param event    The trace event kind
 *  @param agent    The agent involved (may be NULL for global events)
 *  @param data     Event-specific data (message pointer for send/recv, NULL otherwise)
 *  @param duration_us  Duration in microseconds (for HANDLE events, 0 otherwise) */
typedef void (*mapanare_trace_hook_fn)(
    mapanare_trace_event_t event,
    const mapanare_agent_t *agent,
    void *data,
    int64_t duration_us
);

/** Set the global trace hook. Pass NULL to disable tracing. */
MAPANARE_EXPORT void mapanare_trace_set_hook(mapanare_trace_hook_fn hook);

/** Get the current trace hook (for chaining). */
MAPANARE_EXPORT mapanare_trace_hook_fn mapanare_trace_get_hook(void);

/* -----------------------------------------------------------------------
 * 9. Cooperative Scheduler — single-threaded agent execution for mobile
 *
 * On mobile targets (MAPANARE_DEFAULT_SCHED_COOPERATIVE == 1), agents
 * run cooperatively on a single thread instead of spawning one thread
 * per agent.  The scheduler uses a circular ready queue and runs each
 * agent for up to `max_steps` message-handling iterations before
 * yielding to the next agent.
 *
 * On desktop, the preemptive thread-per-agent model remains the default.
 * The cooperative scheduler can also be used explicitly on any platform.
 * ----------------------------------------------------------------------- */

typedef struct mapanare_coop_scheduler {
    mapanare_agent_t **ready_queue;   /* circular buffer of ready agents   */
    uint32_t           queue_cap;     /* capacity (power of two)           */
    uint32_t           queue_head;    /* write index (enqueue)             */
    uint32_t           queue_tail;    /* read index  (dequeue)             */
    uint32_t           max_steps;     /* max handler calls per tick (def 1000) */
    mapanare_atomic_i32 running;      /* 1 = running, 0 = stopped          */
} mapanare_coop_scheduler_t;

/** Initialise a cooperative scheduler with the given queue capacity
 *  (rounded up to power of two). */
MAPANARE_EXPORT void mapanare_coop_scheduler_init(mapanare_coop_scheduler_t *sched,
                                                   uint32_t capacity);

/** Destroy the cooperative scheduler (frees ready queue). */
MAPANARE_EXPORT void mapanare_coop_scheduler_destroy(mapanare_coop_scheduler_t *sched);

/** Enqueue an agent into the cooperative scheduler's ready queue.
 *  The agent must already be initialised (mapanare_agent_init).
 *  Returns 0 on success, -1 if the queue is full. */
MAPANARE_EXPORT int  mapanare_coop_scheduler_enqueue(mapanare_coop_scheduler_t *sched,
                                                      mapanare_agent_t *agent);

/** Run one scheduling tick: dequeue one agent, process up to max_steps
 *  messages, re-enqueue if not done.  Returns 1 if work was done, 0 if
 *  queue is empty. */
MAPANARE_EXPORT int  mapanare_coop_scheduler_step(mapanare_coop_scheduler_t *sched);

/** Run the cooperative scheduler until all agents are done or stop is called.
 *  Returns 0 on clean exit. */
MAPANARE_EXPORT int  mapanare_coop_scheduler_run(mapanare_coop_scheduler_t *sched);

/** Signal the cooperative scheduler to stop. */
MAPANARE_EXPORT void mapanare_coop_scheduler_stop(mapanare_coop_scheduler_t *sched);

/* -----------------------------------------------------------------------
 * 10. Memory profiling helpers
 *
 * Aggregate memory statistics across arenas, intern tables, agents, and
 * ring buffers.  Useful for mobile memory budgets and diagnostics.
 * ----------------------------------------------------------------------- */

typedef struct mapanare_memory_stats {
    size_t arena_allocated;     /* total bytes allocated from arenas      */
    size_t arena_used;          /* bytes currently in use in arenas       */
    size_t intern_count;        /* number of interned strings             */
    size_t intern_bytes;        /* total bytes in intern table values     */
    size_t agent_count;         /* number of live agents                  */
    size_t ring_allocated;      /* total ring buffer bytes (all agents)   */
} mapanare_memory_stats_t;

/** Collect memory statistics.  Walks the global arena, intern table,
 *  and agent registry to populate `out`. */
MAPANARE_EXPORT void mapanare_memory_stats(mapanare_memory_stats_t *out);

/** Query a single arena's usage: total allocated and bytes used. */
MAPANARE_EXPORT void mapanare_arena_stats(const MnArena *arena,
                                           size_t *out_allocated,
                                           size_t *out_used);

/* -----------------------------------------------------------------------
 * Utility
 * ----------------------------------------------------------------------- */

/** Detect number of physical CPU cores. */
MAPANARE_EXPORT uint32_t mapanare_cpu_count(void);

/** Ensure the global thread pool is initialized (lazy init on first use).
 *  Thread-safe: uses atomic spinlock for one-time initialization.
 *  On mobile (MAPANARE_DEFAULT_SCHED_COOPERATIVE), the thread pool is
 *  still created for non-agent background work but with fewer threads.
 *  Returns pointer to the global pool. */
MAPANARE_EXPORT mapanare_thread_pool_t *mapanare_ensure_pool(void);

/** Destroy the global lazy-initialized thread pool (call at shutdown). */
MAPANARE_EXPORT void mapanare_pool_destroy_global(void);

/* -----------------------------------------------------------------------
 * Multi-threaded work-stealing coroutine scheduler (v4.93.0)
 *
 * N worker threads, each with a Chase-Lev work-stealing deque.
 * When idle, threads steal from random peers. N=1 backward
 * compatible with the v4.92.0 single-threaded model.
 * ----------------------------------------------------------------------- */

/** Initialize the scheduler with N worker threads (0 = auto-detect cores). */
MN_EXPORT void __mn_coro_scheduler_init(uint32_t num_threads);

/** Register a coroutine handle with the scheduler (enqueue for execution). */
MN_EXPORT void __mn_coro_scheduler_register(void *handle);

/** Register that a coroutine handle is waiting on a specific future. */
MN_EXPORT void __mn_coro_register_wait(void *handle, void *future_ptr);

/** Run the scheduler until all coroutines complete. */
MN_EXPORT void __mn_coro_scheduler_run(void);

/** Destroy the global coroutine scheduler (call at shutdown). */
MN_EXPORT void __mn_coro_scheduler_destroy(void);

/** Spawn a coroutine for multi-threaded execution (v4.93.0). */
MN_EXPORT void __mn_coro_spawn(void *handle);

/* -----------------------------------------------------------------------
 * Agents as compiled code uses them
 *
 * An agent is a thread that handles one message at a time. Messages, replies,
 * the agent's state and the agent itself are __mn_box_new boxes: whoever holds
 * a share releases it. Releasing the last share of an agent waits until it has
 * handled the messages already queued and has ended.
 * ----------------------------------------------------------------------- */

/** Handle one message. Borrows both boxes; returns an owned reply or NULL. */
typedef void *(*MnAgentStepFn)(void *state, void *message);

/** Runs on the agent's thread after its last message. Borrows the state. */
typedef void (*MnAgentStopFn)(void *state);

/** Start an agent. Takes a share of `state` (may be NULL). `on_stop` may be
 *  NULL. Returns an owned agent box. */
MN_EXPORT void *__mn_agent_start(const char *name, MnAgentStepFn step,
                                 MnAgentStopFn on_stop, void *state);

/** Queue a message; the agent takes its own share of it. If the queue is full,
 *  wait for room when `wait` is set, otherwise return 0. Returns 1 if queued.
 *  Once the agent has stopped, returns 0, or exits the program if `wait`. */
MN_EXPORT int64_t __mn_agent_put(void *agent, void *message, int64_t wait);

/** Take the oldest reply as an owned box. Waits up to `timeout_ms`, forever if
 *  negative. Returns NULL on timeout or once the agent has stopped and has no
 *  replies left; waiting forever on such an agent exits the program. */
MN_EXPORT void *__mn_agent_take(void *agent, int64_t timeout_ms);

/** Stop an agent early: it finishes the message in progress, queued messages
 *  are dropped, and replies already produced can still be taken. Waits for the
 *  thread to end, unless an agent stops itself. Safe to call more than once. */
MN_EXPORT void __mn_agent_halt(void *agent);

/** Async file read: returns a Future<String> immediately, reads on a thread. */
MN_EXPORT void *__mn_file_read_async(MnString path);

/* v4.105.0 Phase 4 — crash breadcrumbs (async-signal-safe).
 *
 * The compiler driver (or the self-hosted compiler itself, in a later
 * release) calls __mn_set_current_source / __mn_set_current_phase to
 * leave a thread-local trail. On SIGSEGV / SIGABRT / SIGBUS / SIGFPE /
 * SIGILL, the handler installed by __mn_install_crash_handler prints
 * "[CRASH] <signame> during <phase> at <file>:<line>" and a backtrace,
 * using only async-signal-safe primitives. */
MN_EXPORT void __mn_set_current_source(const char *filename, int32_t line);
MN_EXPORT void __mn_set_current_phase(const char *phase);
MN_EXPORT void __mn_install_crash_handler(void);

#endif /* MAPANARE_RUNTIME_H */
