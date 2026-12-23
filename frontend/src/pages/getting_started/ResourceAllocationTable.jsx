/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { Minus, Plus, RotateCcw } from 'lucide-react';
import { cn } from '../../utils/cn';
import DataTable from '../../components/DataTable';

const STORAGE_STEPS_GI = [5, 10, 20, 50, 100, 200, 500];

const NO_SPINNER_CLS =
    '[appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none';

/**
 * Compact segmented numeric stepper without native browser spinner arrows.
 */
const NumberStepper = ({
    id,
    ariaLabel,
    value,
    min = 0.1,
    step = 1,
    onChange,
    invalid = false,
}) => {
    const numVal = Number(value);
    const round = (v) => Math.round(v * 100) / 100;

    const handleDecrement = () => {
        const next = round((Number.isFinite(numVal) ? numVal : min) - step);
        onChange(Math.max(min, next));
    };

    const handleIncrement = () => {
        const next = round((Number.isFinite(numVal) ? numVal : min) + step);
        onChange(next);
    };

    return (
        <div
            className={cn(
                'inline-flex items-center rounded-lg border bg-white dark:bg-slate-900/90 overflow-hidden transition-colors',
                invalid
                    ? 'border-red-500 ring-1 ring-red-500/30'
                    : 'border-slate-200 dark:border-slate-700/80 focus-within:border-blue-500'
            )}
        >
            <button
                type="button"
                aria-label={`Decrease ${ariaLabel}`}
                disabled={Number.isFinite(numVal) && numVal <= min}
                onClick={handleDecrement}
                className="px-1.5 py-1.5 text-slate-500 hover:text-slate-900 hover:bg-slate-100 dark:text-slate-400 dark:hover:text-white dark:hover:bg-slate-800 disabled:opacity-35 disabled:pointer-events-none transition-colors"
            >
                <Minus size={12} />
            </button>
            <input
                id={id}
                type="number"
                min={min}
                step={step}
                aria-label={ariaLabel}
                value={value}
                onChange={(e) => {
                    const parsed = Number(e.target.value);
                    onChange(Number.isFinite(parsed) && parsed >= min ? parsed : min);
                }}
                className={cn(
                    'w-12 bg-transparent text-center text-xs font-mono font-semibold text-slate-900 dark:text-slate-100 focus:outline-none py-1',
                    NO_SPINNER_CLS
                )}
            />
            <button
                type="button"
                aria-label={`Increase ${ariaLabel}`}
                onClick={handleIncrement}
                className="px-1.5 py-1.5 text-slate-500 hover:text-slate-900 hover:bg-slate-100 dark:text-slate-400 dark:hover:text-white dark:hover:bg-slate-800 transition-colors"
            >
                <Plus size={12} />
            </button>
        </div>
    );
};

/**
 * Segmented storage size control supporting direct Kubernetes quantity edits and quick GiB stepping.
 */
const StorageStepper = ({ id, ariaLabel, value, onChange }) => {
    const match = String(value || '').trim().match(/^(\d+)\s*Gi$/i);
    const currentGi = match ? Number(match[1]) : null;

    const stepStorage = (dir) => {
        if (currentGi == null) {
            onChange('10Gi');
            return;
        }
        if (dir > 0) {
            const next = STORAGE_STEPS_GI.find((s) => s > currentGi) ?? currentGi + 100;
            onChange(`${next}Gi`);
        } else {
            const prev = [...STORAGE_STEPS_GI].reverse().find((s) => s < currentGi) ?? Math.max(1, currentGi - 5);
            onChange(`${prev}Gi`);
        }
    };

    return (
        <div className="inline-flex items-center rounded-lg border border-slate-200 dark:border-slate-700/80 bg-white dark:bg-slate-900/90 overflow-hidden focus-within:border-blue-500 transition-colors">
            <button
                type="button"
                aria-label={`Decrease ${ariaLabel}`}
                disabled={currentGi != null && currentGi <= 1}
                onClick={() => stepStorage(-1)}
                className="px-1.5 py-1.5 text-slate-500 hover:text-slate-900 hover:bg-slate-100 dark:text-slate-400 dark:hover:text-white dark:hover:bg-slate-800 disabled:opacity-35 disabled:pointer-events-none transition-colors"
            >
                <Minus size={12} />
            </button>
            <input
                id={id}
                type="text"
                aria-label={ariaLabel}
                value={value}
                onChange={(e) => onChange(e.target.value)}
                className="w-14 bg-transparent text-center text-xs font-mono font-semibold text-slate-900 dark:text-slate-100 focus:outline-none py-1"
            />
            <button
                type="button"
                aria-label={`Increase ${ariaLabel}`}
                onClick={() => stepStorage(1)}
                className="px-1.5 py-1.5 text-slate-500 hover:text-slate-900 hover:bg-slate-100 dark:text-slate-400 dark:hover:text-white dark:hover:bg-slate-800 transition-colors"
            >
                <Plus size={12} />
            </button>
        </div>
    );
};

/**
 * Editable per-service resource allocation table for the Quickstart Wizard Configure stage.
 */
const ResourceAllocationTable = ({
    steps = [],
    namePrefix = '',
    sizePreset = 'dev',
    stepOverrides = {},
    hasAllocationErrors = false,
    onUpdateOverride,
    onResetOverrides,
}) => {
    if (!steps.length) return null;

    const hasOverrides = Object.keys(stepOverrides).length > 0;


    const getStepCtx = (step) => {
                            const basePreset = step.presets?.[sizePreset] || {};
                            const cfg = { ...basePreset, ...(stepOverrides[step.step_key] || {}) };
                            const isDoris =
                                basePreset.fe_replicas != null ||
                                basePreset.be_replicas != null ||
                                basePreset.fe_storage_size != null;
                            const isDecoupledDoris =
                                isDoris &&
                                (step.service_key === 'doris_disaggregated' || basePreset.ms_replicas != null);
                            const isFoundationDB =
                                step.service_key === 'foundationdb' ||
                                basePreset.log_count != null;
                            const isSuperset =
                                basePreset.web_cpu_request != null ||
                                basePreset.worker_cpu_request != null ||
                                basePreset.scheduler_cpu_request != null;
                            const replicaField =
                                basePreset.instances != null
                                    ? 'instances'
                                    : basePreset.replica_count != null
                                    ? 'replica_count'
                                    : null;

                            const cpuInvalid =
                                cfg.cpu_request != null &&
                                cfg.cpu_limit != null &&
                                Number(cfg.cpu_request) > Number(cfg.cpu_limit);
                            const memInvalid =
                                cfg.mem_request != null &&
                                cfg.mem_limit != null &&
                                Number(cfg.mem_request) > Number(cfg.mem_limit);


        return { basePreset, cfg, isDoris, isDecoupledDoris, isFoundationDB, isSuperset, replicaField, cpuInvalid, memInvalid };
    };

    const columns = [
        {
            key: 'service',
            label: 'Service',
            render: (step) => (
                <>
                                        <div className="font-semibold text-slate-900 dark:text-white">
                                            {step.label}
                                        </div>
                                        <div className="text-xs font-mono text-slate-400">
                                            {namePrefix.trim().toLowerCase()}
                                            {step.name_suffix}
                                        </div>

                </>
            ),
        },
        {
            key: 'replicas',
            label: 'Replicas',
            align: 'right',
            render: (step) => {
                const { cfg, isDoris, isDecoupledDoris, isFoundationDB, replicaField } = getStepCtx(step);
                return (
                    <>
                                        {isDoris ? (
                                            <div className="flex flex-col items-end gap-1.5">
                                                <div className="flex items-center justify-end gap-1.5">
                                                    <span className="text-xs font-semibold text-slate-400 w-5 text-right">FE</span>
                                                    <NumberStepper
                                                        ariaLabel={`${step.label} FE replicas`}
                                                        value={cfg.fe_replicas ?? 1}
                                                        min={1}
                                                        step={1}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'fe_replicas', v)}
                                                    />
                                                </div>
                                                <div className="flex items-center justify-end gap-1.5">
                                                    <span className="text-xs font-semibold text-slate-400 w-5 text-right">BE</span>
                                                    <NumberStepper
                                                        ariaLabel={`${step.label} BE replicas`}
                                                        value={cfg.be_replicas ?? 1}
                                                        min={1}
                                                        step={1}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'be_replicas', v)}
                                                    />
                                                </div>
                                                {isDecoupledDoris && (
                                                    <div className="flex items-center justify-end gap-1.5">
                                                        <span className="text-xs font-semibold text-slate-400 w-5 text-right">MS</span>
                                                        <NumberStepper
                                                            ariaLabel={`${step.label} MS replicas`}
                                                            value={cfg.ms_replicas ?? 1}
                                                            min={1}
                                                            step={1}
                                                            onChange={(v) => onUpdateOverride(step.step_key, 'ms_replicas', v)}
                                                        />
                                                    </div>
                                                )}
                                            </div>
                                        ) : isFoundationDB ? (
                                            <div className="flex flex-col items-end gap-1.5">
                                                {[
                                                    { key: 'cluster_controller_count', label: 'Ctrl', min: 1 },
                                                    { key: 'log_count', label: 'Log', min: 3 },
                                                    { key: 'storage_count', label: 'Stor', min: 2 },
                                                    { key: 'stateless_count', label: 'Stateless', min: 1 },
                                                ].map(({ key, label, min }) => (
                                                    <div key={key} className="flex items-center justify-end gap-1.5">
                                                        <span className="text-xs font-semibold text-slate-400 w-12 text-right">{label}</span>
                                                        <NumberStepper
                                                            ariaLabel={`${step.label} ${label} count`}
                                                            value={cfg[key] ?? min}
                                                            min={min}
                                                            step={1}
                                                            onChange={(v) => onUpdateOverride(step.step_key, key, v)}
                                                        />
                                                    </div>
                                                ))}
                                            </div>
                                        ) : replicaField ? (
                                            <NumberStepper
                                                id={`wizard-alloc-${step.step_key}-replicas`}
                                                ariaLabel={`${step.label} replicas`}
                                                value={cfg[replicaField] ?? 1}
                                                min={1}
                                                step={replicaField === 'instances' ? 2 : 1}
                                                onChange={(v) => onUpdateOverride(step.step_key, replicaField, v)}
                                            />
                                        ) : (
                                            <span className="inline-flex items-center px-2.5 py-1 rounded-md bg-slate-100 dark:bg-slate-800/70 text-slate-500 dark:text-slate-400 font-mono">
                                                1
                                            </span>
                                        )}

                    </>
                );
            },
        },
        {
            key: 'cpu',
            label: 'CPU (Req / Limit vCPU)',
            align: 'right',
            render: (step) => {
                const { basePreset, cfg, isDoris, isDecoupledDoris, isFoundationDB, isSuperset, cpuInvalid } = getStepCtx(step);
                return (
                    <>
                                        {isDoris ? (
                                            <div className="flex flex-col items-end gap-1.5">
                                                <div className="flex items-center justify-end gap-1.5">
                                                    <span className="text-xs font-semibold text-slate-400 w-5 text-right">FE</span>
                                                    <NumberStepper
                                                        ariaLabel={`${step.label} FE CPU request`}
                                                        value={cfg.fe_cpu_request ?? 0.5}
                                                        min={0.25}
                                                        step={0.25}
                                                        invalid={Number(cfg.fe_cpu_request) > Number(cfg.fe_cpu_limit)}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'fe_cpu_request', v)}
                                                    />
                                                    <span className="text-slate-400">/</span>
                                                    <NumberStepper
                                                        ariaLabel={`${step.label} FE CPU limit`}
                                                        value={cfg.fe_cpu_limit ?? 2}
                                                        min={0.25}
                                                        step={0.25}
                                                        invalid={Number(cfg.fe_cpu_request) > Number(cfg.fe_cpu_limit)}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'fe_cpu_limit', v)}
                                                    />
                                                </div>
                                                <div className="flex items-center justify-end gap-1.5">
                                                    <span className="text-xs font-semibold text-slate-400 w-5 text-right">BE</span>
                                                    <NumberStepper
                                                        ariaLabel={`${step.label} BE CPU request`}
                                                        value={cfg.be_cpu_request ?? 0.5}
                                                        min={0.25}
                                                        step={0.25}
                                                        invalid={Number(cfg.be_cpu_request) > Number(cfg.be_cpu_limit)}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'be_cpu_request', v)}
                                                    />
                                                    <span className="text-slate-400">/</span>
                                                    <NumberStepper
                                                        ariaLabel={`${step.label} BE CPU limit`}
                                                        value={cfg.be_cpu_limit ?? 2}
                                                        min={0.25}
                                                        step={0.25}
                                                        invalid={Number(cfg.be_cpu_request) > Number(cfg.be_cpu_limit)}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'be_cpu_limit', v)}
                                                    />
                                                </div>
                                                {isDecoupledDoris && (
                                                    <div className="flex items-center justify-end gap-1.5">
                                                        <span className="text-xs font-semibold text-slate-400 w-5 text-right">MS</span>
                                                        <NumberStepper
                                                            ariaLabel={`${step.label} MS CPU request`}
                                                            value={cfg.ms_cpu_request ?? 0.5}
                                                            min={0.25}
                                                            step={0.25}
                                                            invalid={Number(cfg.ms_cpu_request) > Number(cfg.ms_cpu_limit)}
                                                            onChange={(v) => onUpdateOverride(step.step_key, 'ms_cpu_request', v)}
                                                        />
                                                        <span className="text-slate-400">/</span>
                                                        <NumberStepper
                                                            ariaLabel={`${step.label} MS CPU limit`}
                                                            value={cfg.ms_cpu_limit ?? 1}
                                                            min={0.25}
                                                            step={0.25}
                                                            invalid={Number(cfg.ms_cpu_request) > Number(cfg.ms_cpu_limit)}
                                                            onChange={(v) => onUpdateOverride(step.step_key, 'ms_cpu_limit', v)}
                                                        />
                                                    </div>
                                                )}
                                            </div>
                                        ) : isFoundationDB ? (
                                            <div className="flex flex-col items-end gap-1.5">
                                                {[
                                                    { key: 'controller', label: 'Ctrl', defReq: 0.25, defLim: 0.5 },
                                                    { key: 'log', label: 'Log', defReq: 0.25, defLim: 0.5 },
                                                    { key: 'storage', label: 'Stor', defReq: 0.25, defLim: 0.5 },
                                                    { key: 'stateless', label: 'Stateless', defReq: 0.25, defLim: 0.5 },
                                                ].map(({ key, label, defReq, defLim }) => {
                                                    const reqField = `${key}_cpu_request`;
                                                    const limField = `${key}_cpu_limit`;
                                                    const isInvalid = Number(cfg[reqField]) > Number(cfg[limField]);
                                                    return (
                                                        <div key={key} className="flex items-center justify-end gap-1.5">
                                                            <span className="text-xs font-semibold text-slate-400 w-12 text-right">{label}</span>
                                                            <NumberStepper
                                                                ariaLabel={`${step.label} ${label} CPU request`}
                                                                value={cfg[reqField] ?? defReq}
                                                                min={0.25}
                                                                step={0.25}
                                                                invalid={isInvalid}
                                                                onChange={(v) => onUpdateOverride(step.step_key, reqField, v)}
                                                            />
                                                            <span className="text-slate-400">/</span>
                                                            <NumberStepper
                                                                ariaLabel={`${step.label} ${label} CPU limit`}
                                                                value={cfg[limField] ?? defLim}
                                                                min={0.25}
                                                                step={0.25}
                                                                invalid={isInvalid}
                                                                onChange={(v) => onUpdateOverride(step.step_key, limField, v)}
                                                            />
                                                        </div>
                                                    );
                                                })}
                                            </div>
                                        ) : isSuperset ? (
                                            <div className="flex flex-col items-end gap-1.5">
                                                {[
                                                    { key: 'web', label: 'Web', defReq: 0.5, defLim: 2 },
                                                    { key: 'worker', label: 'Worker', defReq: 0.5, defLim: 2 },
                                                    { key: 'scheduler', label: 'Sched', defReq: 0.25, defLim: 1 },
                                                ].map(({ key, label, defReq, defLim }) => {
                                                    const reqField = `${key}_cpu_request`;
                                                    const limField = `${key}_cpu_limit`;
                                                    const isInvalid = Number(cfg[reqField]) > Number(cfg[limField]);
                                                    return (
                                                        <div key={key} className="flex items-center justify-end gap-1.5">
                                                            <span className="text-xs font-semibold text-slate-400 w-10 text-right">{label}</span>
                                                            <NumberStepper
                                                                ariaLabel={`${step.label} ${label} CPU request`}
                                                                value={cfg[reqField] ?? defReq}
                                                                min={0.1}
                                                                step={0.1}
                                                                invalid={isInvalid}
                                                                onChange={(v) => onUpdateOverride(step.step_key, reqField, v)}
                                                            />
                                                            <span className="text-slate-400">/</span>
                                                            <NumberStepper
                                                                ariaLabel={`${step.label} ${label} CPU limit`}
                                                                value={cfg[limField] ?? defLim}
                                                                min={0.1}
                                                                step={0.1}
                                                                invalid={isInvalid}
                                                                onChange={(v) => onUpdateOverride(step.step_key, limField, v)}
                                                            />
                                                        </div>
                                                    );
                                                })}
                                            </div>
                                        ) : (basePreset.cpu_request != null || basePreset.cpu_limit != null) ? (
                                            <div className="flex items-center justify-end gap-1.5">
                                                <NumberStepper
                                                    id={`wizard-alloc-${step.step_key}-cpu-req`}
                                                    ariaLabel={`${step.label} CPU request`}
                                                    value={cfg.cpu_request ?? 0.25}
                                                    min={0.25}
                                                    step={0.25}
                                                    invalid={cpuInvalid}
                                                    onChange={(v) => onUpdateOverride(step.step_key, 'cpu_request', v)}
                                                />
                                                <span className="text-slate-400">/</span>
                                                <NumberStepper
                                                    id={`wizard-alloc-${step.step_key}-cpu-lim`}
                                                    ariaLabel={`${step.label} CPU limit`}
                                                    value={cfg.cpu_limit ?? 1}
                                                    min={0.25}
                                                    step={0.25}
                                                    invalid={cpuInvalid}
                                                    onChange={(v) => onUpdateOverride(step.step_key, 'cpu_limit', v)}
                                                />
                                            </div>
                                        ) : (
                                            <span className="text-slate-400">—</span>
                                        )}

                    </>
                );
            },
        },
        {
            key: 'memory',
            label: 'RAM (Req / Limit GiB)',
            align: 'right',
            render: (step) => {
                const { basePreset, cfg, isDoris, isDecoupledDoris, isFoundationDB, isSuperset, memInvalid } = getStepCtx(step);
                return (
                    <>
                                        {isDoris ? (
                                            <div className="flex flex-col items-end gap-1.5">
                                                <div className="flex items-center justify-end gap-1.5">
                                                    <span className="text-xs font-semibold text-slate-400 w-5 text-right">FE</span>
                                                    <NumberStepper
                                                        ariaLabel={`${step.label} FE RAM request`}
                                                        value={cfg.fe_mem_request ?? 1}
                                                        min={0.5}
                                                        step={0.5}
                                                        invalid={Number(cfg.fe_mem_request) > Number(cfg.fe_mem_limit)}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'fe_mem_request', v)}
                                                    />
                                                    <span className="text-slate-400">/</span>
                                                    <NumberStepper
                                                        ariaLabel={`${step.label} FE RAM limit`}
                                                        value={cfg.fe_mem_limit ?? 2}
                                                        min={0.5}
                                                        step={0.5}
                                                        invalid={Number(cfg.fe_mem_request) > Number(cfg.fe_mem_limit)}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'fe_mem_limit', v)}
                                                    />
                                                </div>
                                                <div className="flex items-center justify-end gap-1.5">
                                                    <span className="text-xs font-semibold text-slate-400 w-5 text-right">BE</span>
                                                    <NumberStepper
                                                        ariaLabel={`${step.label} BE RAM request`}
                                                        value={cfg.be_mem_request ?? 1}
                                                        min={0.5}
                                                        step={0.5}
                                                        invalid={Number(cfg.be_mem_request) > Number(cfg.be_mem_limit)}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'be_mem_request', v)}
                                                    />
                                                    <span className="text-slate-400">/</span>
                                                    <NumberStepper
                                                        ariaLabel={`${step.label} BE RAM limit`}
                                                        value={cfg.be_mem_limit ?? 2}
                                                        min={0.5}
                                                        step={0.5}
                                                        invalid={Number(cfg.be_mem_request) > Number(cfg.be_mem_limit)}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'be_mem_limit', v)}
                                                    />
                                                </div>
                                                {isDecoupledDoris && (
                                                    <div className="flex items-center justify-end gap-1.5">
                                                        <span className="text-xs font-semibold text-slate-400 w-5 text-right">MS</span>
                                                        <NumberStepper
                                                            ariaLabel={`${step.label} MS RAM request`}
                                                            value={cfg.ms_mem_request ?? 1}
                                                            min={0.5}
                                                            step={0.5}
                                                            invalid={Number(cfg.ms_mem_request) > Number(cfg.ms_mem_limit)}
                                                            onChange={(v) => onUpdateOverride(step.step_key, 'ms_mem_request', v)}
                                                        />
                                                        <span className="text-slate-400">/</span>
                                                        <NumberStepper
                                                            ariaLabel={`${step.label} MS RAM limit`}
                                                            value={cfg.ms_mem_limit ?? 2}
                                                            min={0.5}
                                                            step={0.5}
                                                            invalid={Number(cfg.ms_mem_request) > Number(cfg.ms_mem_limit)}
                                                            onChange={(v) => onUpdateOverride(step.step_key, 'ms_mem_limit', v)}
                                                        />
                                                    </div>
                                                )}
                                            </div>
                                        ) : isFoundationDB ? (
                                            <div className="flex flex-col items-end gap-1.5">
                                                {[
                                                    { key: 'controller', label: 'Ctrl', defReq: 0.5, defLim: 1 },
                                                    { key: 'log', label: 'Log', defReq: 1, defLim: 2 },
                                                    { key: 'storage', label: 'Stor', defReq: 1, defLim: 2 },
                                                    { key: 'stateless', label: 'Stateless', defReq: 0.5, defLim: 1 },
                                                ].map(({ key, label, defReq, defLim }) => {
                                                    const reqField = `${key}_mem_request`;
                                                    const limField = `${key}_mem_limit`;
                                                    const isInvalid = Number(cfg[reqField]) > Number(cfg[limField]);
                                                    return (
                                                        <div key={key} className="flex items-center justify-end gap-1.5">
                                                            <span className="text-xs font-semibold text-slate-400 w-12 text-right">{label}</span>
                                                            <NumberStepper
                                                                ariaLabel={`${step.label} ${label} RAM request`}
                                                                value={cfg[reqField] ?? defReq}
                                                                min={0.5}
                                                                step={0.5}
                                                                invalid={isInvalid}
                                                                onChange={(v) => onUpdateOverride(step.step_key, reqField, v)}
                                                            />
                                                            <span className="text-slate-400">/</span>
                                                            <NumberStepper
                                                                ariaLabel={`${step.label} ${label} RAM limit`}
                                                                value={cfg[limField] ?? defLim}
                                                                min={0.5}
                                                                step={0.5}
                                                                invalid={isInvalid}
                                                                onChange={(v) => onUpdateOverride(step.step_key, limField, v)}
                                                            />
                                                        </div>
                                                    );
                                                })}
                                            </div>
                                        ) : isSuperset ? (
                                            <div className="flex flex-col items-end gap-1.5">
                                                {[
                                                    { key: 'web', label: 'Web', defReq: 2, defLim: 4 },
                                                    { key: 'worker', label: 'Worker', defReq: 2, defLim: 4 },
                                                    { key: 'scheduler', label: 'Sched', defReq: 0.5, defLim: 1 },
                                                ].map(({ key, label, defReq, defLim }) => {
                                                    const reqField = `${key}_mem_request`;
                                                    const limField = `${key}_mem_limit`;
                                                    const isInvalid = Number(cfg[reqField]) > Number(cfg[limField]);
                                                    return (
                                                        <div key={key} className="flex items-center justify-end gap-1.5">
                                                            <span className="text-xs font-semibold text-slate-400 w-10 text-right">{label}</span>
                                                            <NumberStepper
                                                                ariaLabel={`${step.label} ${label} RAM request`}
                                                                value={cfg[reqField] ?? defReq}
                                                                min={0.5}
                                                                step={0.5}
                                                                invalid={isInvalid}
                                                                onChange={(v) => onUpdateOverride(step.step_key, reqField, v)}
                                                            />
                                                            <span className="text-slate-400">/</span>
                                                            <NumberStepper
                                                                ariaLabel={`${step.label} ${label} RAM limit`}
                                                                value={cfg[limField] ?? defLim}
                                                                min={0.5}
                                                                step={0.5}
                                                                invalid={isInvalid}
                                                                onChange={(v) => onUpdateOverride(step.step_key, limField, v)}
                                                            />
                                                        </div>
                                                    );
                                                })}
                                            </div>
                                        ) : (basePreset.mem_request != null || basePreset.mem_limit != null) ? (
                                            <div className="flex items-center justify-end gap-1.5">
                                                <NumberStepper
                                                    id={`wizard-alloc-${step.step_key}-mem-req`}
                                                    ariaLabel={`${step.label} RAM request`}
                                                    value={cfg.mem_request ?? 0.5}
                                                    min={0.5}
                                                    step={0.5}
                                                    invalid={memInvalid}
                                                    onChange={(v) => onUpdateOverride(step.step_key, 'mem_request', v)}
                                                />
                                                <span className="text-slate-400">/</span>
                                                <NumberStepper
                                                    id={`wizard-alloc-${step.step_key}-mem-lim`}
                                                    ariaLabel={`${step.label} RAM limit`}
                                                    value={cfg.mem_limit ?? 1}
                                                    min={0.5}
                                                    step={0.5}
                                                    invalid={memInvalid}
                                                    onChange={(v) => onUpdateOverride(step.step_key, 'mem_limit', v)}
                                                />
                                            </div>
                                        ) : (
                                            <span className="text-slate-400">—</span>
                                        )}

                    </>
                );
            },
        },
        {
            key: 'storage',
            label: 'Storage',
            align: 'right',
            render: (step) => {
                const { basePreset, cfg, isDoris, isFoundationDB } = getStepCtx(step);
                return (
                    <>
                                        {isDoris ? (
                                            <div className="flex flex-col items-end gap-1.5">
                                                <div className="flex items-center justify-end gap-1.5">
                                                    <span className="text-xs font-semibold text-slate-400 w-5 text-right">FE</span>
                                                    <StorageStepper
                                                        ariaLabel={`${step.label} FE storage`}
                                                        value={cfg.fe_storage_size ?? ''}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'fe_storage_size', v)}
                                                    />
                                                </div>
                                                <div className="flex items-center justify-end gap-1.5">
                                                    <span className="text-xs font-semibold text-slate-400 w-5 text-right">BE</span>
                                                    <StorageStepper
                                                        ariaLabel={`${step.label} BE storage`}
                                                        value={cfg.be_storage_size ?? ''}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'be_storage_size', v)}
                                                    />
                                                </div>
                                            </div>
                                        ) : isFoundationDB ? (
                                            <div className="flex flex-col items-end gap-1.5">
                                                <div className="flex items-center justify-end gap-1.5">
                                                    <span className="text-xs font-semibold text-slate-400 w-8 text-right">Log</span>
                                                    <StorageStepper
                                                        ariaLabel={`${step.label} Log storage`}
                                                        value={cfg.log_storage_size ?? ''}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'log_storage_size', v)}
                                                    />
                                                </div>
                                                <div className="flex items-center justify-end gap-1.5">
                                                    <span className="text-xs font-semibold text-slate-400 w-8 text-right">Stor</span>
                                                    <StorageStepper
                                                        ariaLabel={`${step.label} Storage`}
                                                        value={cfg.storage_size ?? ''}
                                                        onChange={(v) => onUpdateOverride(step.step_key, 'storage_size', v)}
                                                    />
                                                </div>
                                            </div>
                                        ) : basePreset.storage_size != null ? (
                                            <StorageStepper
                                                id={`wizard-alloc-${step.step_key}-storage`}
                                                ariaLabel={`${step.label} storage`}
                                                value={cfg.storage_size ?? ''}
                                                onChange={(v) => onUpdateOverride(step.step_key, 'storage_size', v)}
                                            />
                                        ) : (
                                            <span className="text-slate-400">—</span>
                                        )}

                    </>
                );
            },
        },
    ];

    return (
        <div id="wizard-preset-details" className="space-y-2.5">
            <DataTable
                id="wizard-resource-allocation-table"
                title={`Per-Service Resource Allocation (${sizePreset === 'dev' ? 'Dev / Evaluation' : 'Standard'})`}
                subtitle="Adjust replicas, CPU, RAM, or storage per service"
                rows={steps}
                rowKey={(step) => step.step_key}
                columns={columns}
                headerActions={
                    hasOverrides ? (
                        <button
                            id="wizard-reset-overrides-btn"
                            type="button"
                            onClick={onResetOverrides}
                            className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:text-blue-700 dark:text-blue-400"
                        >
                            <RotateCcw size={12} />
                            Reset to Preset
                        </button>
                    ) : null
                }
                footer={
                    hasAllocationErrors ? (
                        <p className="px-4 py-2.5 border-t border-slate-200 dark:border-slate-800 text-xs text-red-500">
                            CPU and RAM requests cannot exceed their corresponding limits.
                        </p>
                    ) : null
                }
            />
        </div>
    );
};

export default ResourceAllocationTable;
