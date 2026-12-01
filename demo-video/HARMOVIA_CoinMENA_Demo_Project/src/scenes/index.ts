import React from 'react';
import { Scene01Hook } from './Scene01Hook';
import { Scene02Monitoring } from './Scene02Monitoring';
import { Scene03Agents } from './Scene03Agents';
import { Scene04Deliverables } from './Scene04Deliverables';
import { Scene05Publication } from './Scene05Publication';
import { Scene06Close } from './Scene06Close';

export const SCENE_COMPONENTS: Record<string, React.FC> = {
  Scene01Hook,
  Scene02Monitoring,
  Scene03Agents,
  Scene04Deliverables,
  Scene05Publication,
  Scene06Close,
};
