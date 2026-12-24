"""systemd 지시어·섹션·specifier 카탈로그 — systemd.directives(7) · systemd.unit(5) 에서 추출.

지시어 이름만 데이터로 옮겼다(2026-12-24, systemd latest 문서). 값 해석·규칙은 직접 구현.
"""

UNIT_KEYS = frozenset({
	'After', 'AllowIsolate', 'AssertACPower', 'AssertArchitecture', 'AssertCPUFeature', 'AssertCPUPressure',
	'AssertCPUs', 'AssertCapability', 'AssertControlGroupController', 'AssertCredential',
	'AssertDirectoryNotEmpty', 'AssertEnvironment', 'AssertFileIsExecutable', 'AssertFileNotEmpty',
	'AssertFirstBoot', 'AssertFraction', 'AssertGroup', 'AssertHost', 'AssertIOPressure',
	'AssertKernelCommandLine', 'AssertKernelModuleLoaded', 'AssertKernelVersion', 'AssertMachineTag',
	'AssertMemory', 'AssertMemoryPressure', 'AssertNeedsUpdate', 'AssertOSRelease', 'AssertPathExists',
	'AssertPathExistsGlob', 'AssertPathIsDirectory', 'AssertPathIsEncrypted', 'AssertPathIsMountPoint',
	'AssertPathIsReadWrite', 'AssertPathIsSocket', 'AssertPathIsSymbolicLink', 'AssertSecurity', 'AssertUser',
	'AssertVersion', 'AssertVirtualization', 'Before', 'BindsTo', 'CollectMode', 'ConditionACPower',
	'ConditionArchitecture', 'ConditionCPUFeature', 'ConditionCPUPressure', 'ConditionCPUs',
	'ConditionCapability', 'ConditionControlGroupController', 'ConditionCredential',
	'ConditionDirectoryNotEmpty', 'ConditionEnvironment', 'ConditionFileIsExecutable', 'ConditionFileNotEmpty',
	'ConditionFirmware', 'ConditionFirstBoot', 'ConditionFraction', 'ConditionGroup', 'ConditionHost',
	'ConditionIOPressure', 'ConditionKernelCommandLine', 'ConditionKernelModuleLoaded',
	'ConditionKernelVersion', 'ConditionMachineTag', 'ConditionMemory', 'ConditionMemoryPressure',
	'ConditionNeedsUpdate', 'ConditionOSRelease', 'ConditionPathExists', 'ConditionPathExistsGlob',
	'ConditionPathIsDirectory', 'ConditionPathIsEncrypted', 'ConditionPathIsMountPoint',
	'ConditionPathIsReadWrite', 'ConditionPathIsSocket', 'ConditionPathIsSymbolicLink', 'ConditionSecurity',
	'ConditionUser', 'ConditionVersion', 'ConditionVirtualization', 'Conflicts', 'DefaultDependencies',
	'Description', 'Documentation', 'FailureAction', 'FailureActionExitStatus', 'IgnoreOnIsolate',
	'JobRunningTimeoutSec', 'JobTimeoutAction', 'JobTimeoutRebootArgument', 'JobTimeoutSec', 'JoinsNamespaceOf',
	'OnFailure', 'OnFailureJobMode', 'OnSuccess', 'OnSuccessJobMode', 'PartOf', 'PropagatesReloadTo',
	'PropagatesStopTo', 'RebootArgument', 'RefuseManualStart', 'RefuseManualStop', 'ReloadPropagatedFrom',
	'Requires', 'RequiresMountsFor', 'Requisite', 'SourcePath', 'StartLimitAction', 'StartLimitBurst',
	'StartLimitIntervalSec', 'StopPropagatedFrom', 'StopWhenUnneeded', 'SuccessAction',
	'SuccessActionExitStatus', 'SurviveFinalKillSignal', 'Tags', 'UpheldBy', 'Upholds', 'Wants',
	'WantsMountsFor',
})

INSTALL_KEYS = frozenset({
	'Alias', 'Also', 'DefaultInstance', 'RequiredBy', 'WantedBy',
})

SERVICE_KEYS = frozenset({
	'AllowedCPUs', 'AllowedMemoryNodes', 'AmbientCapabilities', 'AppArmorProfile', 'BPFDelegateAttachments',
	'BPFDelegateCommands', 'BPFDelegateMaps', 'BPFDelegatePrograms', 'BPFProgram', 'BindLogSockets',
	'BindNetworkInterface', 'BindPaths', 'BindReadOnlyPaths', 'BusName', 'CPUAffinity',
	'CPUPressureThresholdSec', 'CPUPressureWatch', 'CPUQuota', 'CPUQuotaPeriodSec', 'CPUSchedulingPolicy',
	'CPUSchedulingPriority', 'CPUSchedulingResetOnFork', 'CPUSetPartition', 'CPUWeight', 'CacheDirectory',
	'CacheDirectoryAccounting', 'CacheDirectoryMode', 'CacheDirectoryQuota', 'CapabilityBoundingSet',
	'ConfigurationDirectory', 'ConfigurationDirectoryMode', 'CoredumpFilter', 'CoredumpReceive', 'Delegate',
	'DelegateNamespaces', 'DelegateSubgroup', 'DeviceAllow', 'DevicePolicy', 'DisableControllers',
	'DynamicUser', 'Environment', 'EnvironmentFile', 'ExecCondition', 'ExecPaths', 'ExecReload',
	'ExecReloadPost', 'ExecSearchPath', 'ExecStart', 'ExecStartPost', 'ExecStartPre', 'ExecStop',
	'ExecStopPost', 'ExitType', 'ExtensionDirectories', 'ExtensionImagePolicy', 'ExtensionImages',
	'FileDescriptorStoreMax', 'FileDescriptorStorePreserve', 'FinalKillSignal', 'Group', 'GuessMainPID',
	'IOAccounting', 'IODeviceLatencyTargetSec', 'IODeviceWeight', 'IOPressureThresholdSec', 'IOPressureWatch',
	'IOReadBandwidthMax', 'IOReadIOPSMax', 'IOSchedulingClass', 'IOSchedulingPriority', 'IOUringFilter',
	'IOWeight', 'IOWriteBandwidthMax', 'IOWriteIOPSMax', 'IPAccounting', 'IPAddressAllow', 'IPAddressDeny',
	'IPCNamespacePath', 'IPEgressFilterPath', 'IPIngressFilterPath', 'IgnoreSIGPIPE', 'ImportCredential',
	'InaccessiblePaths', 'KeyringMode', 'KillMode', 'KillSignal', 'LUOSession', 'LimitAS', 'LimitCORE',
	'LimitCPU', 'LimitDATA', 'LimitFSIZE', 'LimitLOCKS', 'LimitMEMLOCK', 'LimitMSGQUEUE', 'LimitNICE',
	'LimitNOFILE', 'LimitNPROC', 'LimitRSS', 'LimitRTPRIO', 'LimitRTTIME', 'LimitSIGPENDING', 'LimitSTACK',
	'LoadCredential', 'LoadCredentialEncrypted', 'LockPersonality', 'LogExtraFields', 'LogFilterPatterns',
	'LogLevelMax', 'LogNamespace', 'LogRateLimitBurst', 'LogRateLimitIntervalSec', 'LogsDirectory',
	'LogsDirectoryAccounting', 'LogsDirectoryMode', 'LogsDirectoryQuota', 'ManagedOOMMemoryPressure',
	'ManagedOOMMemoryPressureDurationSec', 'ManagedOOMMemoryPressureLimit', 'ManagedOOMPreference',
	'ManagedOOMSwap', 'MemoryAccounting', 'MemoryDenyWriteExecute', 'MemoryHigh', 'MemoryKSM', 'MemoryLow',
	'MemoryMax', 'MemoryMin', 'MemoryPressureThresholdSec', 'MemoryPressureWatch', 'MemorySwapMax', 'MemoryTHP',
	'MemoryZSwapMax', 'MemoryZSwapWriteback', 'MountAPIVFS', 'MountFlags', 'MountImagePolicy', 'MountImages',
	'NFTSet', 'NUMAMask', 'NUMAPolicy', 'NetworkNamespacePath', 'Nice', 'NoExecPaths', 'NoNewPrivileges',
	'NonBlocking', 'NotifyAccess', 'OOMPolicy', 'OOMRules', 'OOMScoreAdjust', 'OpenFile', 'PAMName', 'PIDFile',
	'PassEnvironment', 'Personality', 'PrivateBPF', 'PrivateDevices', 'PrivateIPC', 'PrivateMounts',
	'PrivateNetwork', 'PrivatePIDs', 'PrivateTmp', 'PrivateUsers', 'ProcSubset', 'ProtectClock',
	'ProtectControlGroups', 'ProtectHome', 'ProtectHostname', 'ProtectKernelLogs', 'ProtectKernelModules',
	'ProtectKernelTunables', 'ProtectProc', 'ProtectSystem', 'ReadOnlyPaths', 'ReadWritePaths',
	'RefreshOnReload', 'ReloadSignal', 'RemainAfterExit', 'RemoveIPC', 'Restart', 'RestartForceExitStatus',
	'RestartKillSignal', 'RestartMaxDelaySec', 'RestartMode', 'RestartPreventExitStatus',
	'RestartRandomizedDelaySec', 'RestartSec', 'RestartSteps', 'RestrictAddressFamilies', 'RestrictFileSystems',
	'RestrictNamespaces', 'RestrictNetworkInterfaces', 'RestrictRealtime', 'RestrictSUIDSGID', 'RootDirectory',
	'RootDirectoryStartOnly', 'RootEphemeral', 'RootHash', 'RootHashSignature', 'RootImage', 'RootImageOptions',
	'RootImagePolicy', 'RootMStack', 'RootVerity', 'RuntimeDirectory', 'RuntimeDirectoryMode',
	'RuntimeDirectoryPreserve', 'RuntimeMaxSec', 'RuntimeRandomizedExtraSec', 'SELinuxContext', 'SecureBits',
	'SendSIGHUP', 'SendSIGKILL', 'SetCredential', 'SetCredentialEncrypted', 'SetLoginEnvironment', 'Slice',
	'SmackProcessLabel', 'SocketBindAllow', 'SocketBindDeny', 'Sockets', 'StandardError', 'StandardInput',
	'StandardInputData', 'StandardInputText', 'StandardOutput', 'StartupAllowedCPUs',
	'StartupAllowedMemoryNodes', 'StartupCPUWeight', 'StartupIOWeight', 'StartupMemoryHigh', 'StartupMemoryLow',
	'StartupMemoryMax', 'StartupMemorySwapMax', 'StartupMemoryZSwapMax', 'StateDirectory',
	'StateDirectoryAccounting', 'StateDirectoryMode', 'StateDirectoryQuota', 'SuccessExitStatus',
	'SupplementaryGroups', 'SyslogFacility', 'SyslogIdentifier', 'SyslogLevel', 'SyslogLevelPrefix',
	'SystemCallArchitectures', 'SystemCallErrorNumber', 'SystemCallFilter', 'SystemCallLog', 'TTYColumns',
	'TTYPath', 'TTYReset', 'TTYRows', 'TTYVHangup', 'TTYVTDisallocate', 'TasksAccounting', 'TasksMax',
	'TemporaryFileSystem', 'TimeoutAbortSec', 'TimeoutCleanSec', 'TimeoutSec', 'TimeoutStartFailureMode',
	'TimeoutStartSec', 'TimeoutStopFailureMode', 'TimeoutStopSec', 'TimerSlackNSec', 'Type', 'UMask',
	'USBFunctionDescriptors', 'USBFunctionStrings', 'UnsetEnvironment', 'User', 'UserNamespacePath',
	'UtmpIdentifier', 'UtmpMode', 'WatchdogSec', 'WatchdogSignal', 'WorkingDirectory',
})

SOCKET_KEYS = frozenset({
	'Accept', 'AcceptFileDescriptors', 'Backlog', 'BindIPv6Only', 'BindToDevice', 'Broadcast', 'DeferAcceptSec',
	'DeferTrigger', 'DeferTriggerMaxSec', 'DirectoryMode', 'ExecStartPost', 'ExecStartPre', 'ExecStopPost',
	'ExecStopPre', 'FileDescriptorName', 'FlushPending', 'FreeBind', 'IPTOS', 'IPTTL', 'KeepAlive',
	'KeepAliveIntervalSec', 'KeepAliveProbes', 'KeepAliveTimeSec', 'ListenDatagram', 'ListenFIFO',
	'ListenMessageQueue', 'ListenNetlink', 'ListenSequentialPacket', 'ListenSpecial', 'ListenStream',
	'ListenUSBFunction', 'Mark', 'MaxConnections', 'MaxConnectionsPerSource', 'MessageQueueMaxMessages',
	'MessageQueueMessageSize', 'NoDelay', 'PassCredentials', 'PassFileDescriptorsToExec', 'PassPIDFD',
	'PassPacketInfo', 'PassSecurity', 'PipeSize', 'PollLimitBurst', 'PollLimitIntervalSec', 'Priority',
	'ReceiveBuffer', 'RemoveOnStop', 'ReusePort', 'SELinuxContextFromNet', 'SendBuffer', 'Service',
	'SmackLabel', 'SmackLabelIPIn', 'SmackLabelIPOut', 'SocketGroup', 'SocketMode', 'SocketProtocol',
	'SocketUser', 'Symlinks', 'TCPCongestion', 'TimeoutSec', 'Timestamping', 'Transparent', 'TriggerLimitBurst',
	'TriggerLimitIntervalSec', 'Writable', 'XAttrAccept', 'XAttrEntryPoint', 'XAttrListen',
})

TIMER_KEYS = frozenset({
	'AccuracySec', 'DeferReactivation', 'FixedRandomDelay', 'OnActiveSec', 'OnBootSec', 'OnCalendar',
	'OnClockChange', 'OnStartupSec', 'OnTimezoneChange', 'OnUnitActiveSec', 'OnUnitInactiveSec', 'Persistent',
	'RandomizedDelaySec', 'RandomizedOffsetSec', 'RemainAfterElapse', 'Unit', 'WakeSystem',
})

MOUNT_KEYS = frozenset({
	'DirectoryMode', 'ForceUnmount', 'LazyUnmount', 'Options', 'ReadWriteOnly', 'SloppyOptions', 'TimeoutSec',
	'Type', 'What', 'Where', 'x-systemd.after', 'x-systemd.before', 'x-systemd.device-bound',
	'x-systemd.device-timeout', 'x-systemd.graceful-option', 'x-systemd.idle-timeout',
	'x-systemd.mount-timeout', 'x-systemd.onfailure', 'x-systemd.required-by', 'x-systemd.requires',
	'x-systemd.requires-mounts-for', 'x-systemd.wanted-by', 'x-systemd.wants', 'x-systemd.wants-mounts-for',
})

PATH_KEYS = frozenset({
	'DirectoryMode', 'DirectoryNotEmpty', 'MakeDirectory', 'PathChanged', 'PathExists', 'PathExistsGlob',
	'PathModified', 'TriggerLimitBurst', 'TriggerLimitIntervalSec', 'Unit',
})

AUTOMOUNT_KEYS = frozenset({
	'DirectoryMode', 'ExtraOptions', 'TimeoutIdleSec', 'Where',
})

SWAP_KEYS = frozenset({
	'Options', 'Priority', 'TimeoutSec', 'What', 'x-systemd.device-timeout',
})

SLICE_KEYS = frozenset({
	'ActivatingConcurrencyMax', 'ConcurrencyHardMax', 'ConcurrencySoftMax',
})

SCOPE_KEYS = frozenset({
	'AllowedCPUs', 'AllowedMemoryNodes', 'BPFProgram', 'BindNetworkInterface', 'CPUPressureThresholdSec',
	'CPUPressureWatch', 'CPUQuota', 'CPUQuotaPeriodSec', 'CPUSetPartition', 'CPUWeight', 'CoredumpReceive',
	'Delegate', 'DelegateSubgroup', 'DeviceAllow', 'DevicePolicy', 'DisableControllers', 'FinalKillSignal',
	'IOAccounting', 'IODeviceLatencyTargetSec', 'IODeviceWeight', 'IOPressureThresholdSec', 'IOPressureWatch',
	'IOReadBandwidthMax', 'IOReadIOPSMax', 'IOWeight', 'IOWriteBandwidthMax', 'IOWriteIOPSMax', 'IPAccounting',
	'IPAddressAllow', 'IPAddressDeny', 'IPEgressFilterPath', 'IPIngressFilterPath', 'KillMode', 'KillSignal',
	'ManagedOOMMemoryPressure', 'ManagedOOMMemoryPressureDurationSec', 'ManagedOOMMemoryPressureLimit',
	'ManagedOOMPreference', 'ManagedOOMSwap', 'MemoryAccounting', 'MemoryHigh', 'MemoryLow', 'MemoryMax',
	'MemoryMin', 'MemoryPressureThresholdSec', 'MemoryPressureWatch', 'MemorySwapMax', 'MemoryZSwapMax',
	'MemoryZSwapWriteback', 'NFTSet', 'OOMPolicy', 'OOMRules', 'RestartKillSignal', 'RestrictNetworkInterfaces',
	'RuntimeMaxSec', 'RuntimeRandomizedExtraSec', 'SendSIGHUP', 'SendSIGKILL', 'Slice', 'SocketBindAllow',
	'SocketBindDeny', 'StartupAllowedCPUs', 'StartupAllowedMemoryNodes', 'StartupCPUWeight', 'StartupIOWeight',
	'StartupMemoryHigh', 'StartupMemoryLow', 'StartupMemoryMax', 'StartupMemorySwapMax',
	'StartupMemoryZSwapMax', 'TasksAccounting', 'TasksMax', 'WatchdogSignal',
})

TARGET_KEYS = frozenset({
})

DEVICE_KEYS = frozenset({
	'ID_MODEL', 'ID_MODEL_FROM_DATABASE', 'SYSTEMD_ALIAS', 'SYSTEMD_READY', 'SYSTEMD_USER_WANTS',
	'SYSTEMD_WANTS',
})

SECTION_KEYS = {
    "Unit": UNIT_KEYS,
    "Service": SERVICE_KEYS,
    "Install": INSTALL_KEYS,
    "Socket": SOCKET_KEYS,
    "Timer": TIMER_KEYS,
    "Mount": MOUNT_KEYS,
    "Path": PATH_KEYS,
    "Automount": AUTOMOUNT_KEYS,
    "Swap": SWAP_KEYS,
    "Slice": SLICE_KEYS,
    "Scope": SCOPE_KEYS,
    "Target": TARGET_KEYS,
    "Device": DEVICE_KEYS,
}

# 무시해도 되는 섹션 (systemd 가 아는 표준 섹션 밖이면 오타로 본다)
KNOWN_SECTIONS = frozenset(SECTION_KEYS) | {"X-", }

SPECIFIERS = frozenset("aAbBCdDEfgGhHiIjJlLmMnNopPqsStTuUvVwWyY")
