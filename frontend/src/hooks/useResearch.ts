import { useQuery, type UseMutationResult, type UseQueryResult } from "@tanstack/react-query";

import {
  createExperiment,
  createProposal,
  getExperiment,
  getExperiments,
  getHoldoutRun,
  getProposals,
  getResearchCatalog,
  openHoldout,
  retryExperiment,
  retryHoldout,
  reviewProposal,
} from "@/services/researchApi";
import type {
  Experiment,
  ExperimentRequest,
  HoldoutRun,
  Proposal,
  ProposalReview,
  ResearchCatalog,
} from "@/types/research";

import { statusesOf, statusOf, useCommand, usePolledQuery } from "./useAgents";

const ROOT = "research";

export const RESEARCH_QUERY_KEYS = {
  all: [ROOT],
  catalog: [ROOT, "catalog"],
  experiments: [ROOT, "experiments"],
  experiment: (id: string) => [ROOT, "experiment", id],
  holdout: [ROOT, "holdout"],
  proposals: [ROOT, "proposals"],
} as const;

export function useResearchCatalog(): UseQueryResult<ResearchCatalog> {
  return useQuery({
    queryKey: RESEARCH_QUERY_KEYS.catalog,
    queryFn: ({ signal }) => getResearchCatalog(signal),
    retry: false,
  });
}

export function useExperiments(): UseQueryResult<Experiment[]> {
  return usePolledQuery(RESEARCH_QUERY_KEYS.experiments, getExperiments, statusesOf);
}

export function useExperiment(id: string): UseQueryResult<Experiment> {
  return usePolledQuery(
    RESEARCH_QUERY_KEYS.experiment(id),
    (signal) => getExperiment(id, signal),
    statusOf,
  );
}

export function useHoldoutRun(): UseQueryResult<HoldoutRun | null> {
  return usePolledQuery(RESEARCH_QUERY_KEYS.holdout, getHoldoutRun, (run) =>
    run === null ? [] : statusOf(run),
  );
}

export function useCreateExperiment(): UseMutationResult<Experiment, Error, ExperimentRequest> {
  return useCommand(createExperiment, RESEARCH_QUERY_KEYS.all);
}

export function useRetryExperiment(): UseMutationResult<Experiment, Error, string> {
  return useCommand(retryExperiment, RESEARCH_QUERY_KEYS.all);
}

export function useOpenHoldout(): UseMutationResult<HoldoutRun, Error, readonly string[]> {
  return useCommand(openHoldout, RESEARCH_QUERY_KEYS.all);
}

export function useRetryHoldout(): UseMutationResult<HoldoutRun, Error, void> {
  return useCommand(retryHoldout, RESEARCH_QUERY_KEYS.all);
}

export function useProposals(): UseQueryResult<Proposal[]> {
  return usePolledQuery(RESEARCH_QUERY_KEYS.proposals, getProposals, statusesOf);
}

export function useCreateProposal(): UseMutationResult<Proposal, Error, string | null> {
  return useCommand(createProposal, RESEARCH_QUERY_KEYS.all);
}

export function useReviewProposal(): UseMutationResult<Proposal, Error, ProposalReview> {
  return useCommand(reviewProposal, RESEARCH_QUERY_KEYS.all);
}
