import React from 'react';
import { PackageCheck, Clock, XCircle, FastForward, CheckCircle2 } from 'lucide-react';

const STAGES = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED'];
const STAGE_LABELS = ['Placed', 'Accepted', 'Preparing', 'On way', 'Delivered'];

function formatTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true });
}

function formatArrivalTime(createdAtIso, etaMinutes) {
  if (!createdAtIso || !etaMinutes) return '';
  const d = new Date(createdAtIso);
  if (Number.isNaN(d.getTime())) return '';
  d.setMinutes(d.getMinutes() + Number(etaMinutes));
  return d.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true });
}

export default function OrderTracker({ orders, onCancel, onAdvance }) {
  if (!orders || orders.length === 0) {
    return (
      <div className="text-center py-12 text-stone-500 text-sm">
        <PackageCheck className="w-10 h-10 mx-auto mb-2 text-stone-300" />
        No orders yet. Ask Genie to find something delicious!
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {orders.map((order) => {
        const isCancelled = order.status === 'CANCELLED';
        const isDelivered = order.status === 'DELIVERED';
        const canCancel = ['PLACED', 'ACCEPTED'].includes(order.status);
        const idx = STAGES.indexOf(order.status);
        const arrivalTime = formatArrivalTime(order.created_at, order.eta_minutes);
        const placedTime = formatTime(order.created_at);
        const lastEvent = (order.status_history || []).slice(-1)[0];
        const doneTime = formatTime(lastEvent?.at || order.updated_at);

        return (
          <div key={order.order_id} className="rounded-2xl border border-stone-200 bg-white p-4 shadow-xs">
            <div className="flex items-start justify-between gap-2 mb-2">
              <div>
                <div className="font-semibold text-sm text-stone-900">{order.restaurant_name}</div>
                <div className="text-[11px] text-stone-500">
                  <span className="font-mono">{order.order_id}</span>
                  {placedTime ? ` · Ordered ${placedTime}` : ''}
                </div>
              </div>
              <span
                className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                  isCancelled
                    ? 'bg-red-100 text-red-700'
                    : isDelivered
                    ? 'bg-emerald-100 text-emerald-700'
                    : 'bg-orange-100 text-orange-700'
                }`}
              >
                {order.status}
              </span>
            </div>

            <div className="text-xs text-stone-600 space-y-0.5 mb-3">
              {(order.items || []).map((it) => (
                <div key={it.dish_id} className="flex justify-between">
                  <span>{it.quantity}× {it.name}</span>
                  <span>₹{Number(it.line_total).toFixed(0)}</span>
                </div>
              ))}
              <div className="pt-1.5 mt-1.5 border-t border-stone-100 flex justify-between font-semibold text-stone-900">
                <span>Total</span>
                <span>₹{Number(order.total).toFixed(2)}</span>
              </div>
            </div>

            {!isCancelled && (
              <div className="mb-3">
                <div className="grid grid-cols-5 gap-1">
                  {STAGES.map((stage, i) => (
                    <div key={stage} className="text-center">
                      <div
                        title={stage}
                        className={`h-1.5 rounded-full transition-all ${
                          i <= idx ? 'bg-orange-500' : 'bg-stone-200'
                        }`}
                      />
                      <div className={`text-[9px] mt-1 ${i <= idx ? 'text-orange-700 font-semibold' : 'text-stone-400'}`}>
                        {STAGE_LABELS[i]}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="flex items-center justify-between gap-2 text-xs">
              {isDelivered ? (
                <span className="inline-flex items-center gap-1 text-emerald-700 font-medium">
                  <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                  Delivered{doneTime ? ` at ${doneTime}` : ''} · ~{order.eta_minutes}m
                </span>
              ) : isCancelled ? (
                <span className="inline-flex items-center gap-1 text-red-600 font-medium">
                  <XCircle className="w-3.5 h-3.5 shrink-0" />
                  Cancelled{doneTime ? ` at ${doneTime}` : ''}
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 text-stone-700 font-medium">
                  <Clock className="w-3.5 h-3.5 text-orange-500 shrink-0" />
                  {order.eta_minutes} min{arrivalTime ? ` · by ${arrivalTime}` : ''}
                </span>
              )}
              <div className="flex gap-1.5 shrink-0">
                {!isCancelled && !isDelivered && (
                  <button
                    onClick={() => onAdvance(order.order_id)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-stone-100 hover:bg-stone-200 text-stone-700 font-medium"
                  >
                    <FastForward className="w-3 h-3" /> Next Stage
                  </button>
                )}
                {canCancel && (
                  <button
                    onClick={() => onCancel(order.order_id)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-red-50 hover:bg-red-100 text-red-600 font-medium"
                  >
                    <XCircle className="w-3 h-3" /> Cancel
                  </button>
                )}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
