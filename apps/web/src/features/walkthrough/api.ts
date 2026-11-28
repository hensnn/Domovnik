import { useQuery } from "@tanstack/react-query";

import { get, put } from "../../api/client";
import type { Overview, RoomDetail, StopState } from "./logic";

export const useWalkthrough = () =>
  useQuery({ queryKey: ["walkthrough", "overview"], queryFn: () => get<Overview>("/walkthrough") });

export const useWalkthroughRoom = (id: string | undefined) =>
  useQuery({
    queryKey: ["walkthrough", "room", id],
    queryFn: () => get<RoomDetail>(`/walkthrough/${id}`),
    enabled: !!id,
  });

export const walkthroughApi = {
  mark: (locationId: string, state: StopState) =>
    put<{ location_id: string; state: StopState }>(`/walkthrough/${locationId}`, { state }),
};
