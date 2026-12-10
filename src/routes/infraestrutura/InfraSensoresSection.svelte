<script lang="ts">
	import {
		TableBody,
		TableBodyCell,
		TableBodyRow,
		TableHead,
		TableHeadCell,
		Checkbox,
		TableSearch,
		Badge,
		Button,
		PlusOutline,
		ChevronRightOutline
	} from '$lib/uicomponents.js';
	import { colunasRedimensionaveis } from '$lib/tabelaRedimensionavel.js';
	import TableActions from '$lib/components/TableActions.svelte';
	import RowActionsMenu from '$lib/components/RowActionsMenu.svelte';

	type SensorRow = {
		id: string;
		modelo: string;
		camara: string;
		camara_id: string;
		dispositivo: string;
		dispositivo_id: string | null;
		status: string;
		ip_address?: string;
		ativo: boolean;
	};

	let {
		filteredItems = [],
		searchTerm = $bindable(''),
		onOpenModal,
		onEditSensor,
		onDeleteSensor
	}: {
		filteredItems?: SensorRow[];
		searchTerm?: string;
		onOpenModal: () => void;
		onEditSensor: (sensorId: string) => void | Promise<void>;
		onDeleteSensor: (sensorId: string) => void | Promise<void>;
	} = $props();
</script>

<div class="mb-4 flex items-center justify-between">
	<h2 class="h1 text-gray-900 dark:text-white">Sensores Cadastrados</h2>
	<Button color="orange" onclick={onOpenModal}>
		<PlusOutline class="mr-2 w-4" />
		Adicionar Sensor
	</Button>
</div>

<TableSearch
	{@attach colunasRedimensionaveis()}
	placeholder="Buscar por ID, modelo, câmara ou dispositivo..."
	hoverable={true}
	bind:inputValue={searchTerm}
	divClass="overflow-x-auto rounded-xl bg-white dark:bg-gray-800 shadow-none border border-gray-300 dark:border-gray-300"
	innerDivClass="flex flex-col md:flex-row md:flex-wrap items-start justify-between p-4 gap-4"
	searchClass="w-full md:w-1/2"
>
	{#snippet header()}
		<TableActions idPrefix="infra-sensores" filterOptions={['Todos', 'Ativos', 'Inativos']} />
	{/snippet}
	<TableHead>
		<TableHeadCell class="p-4!"><Checkbox /></TableHeadCell>
		<TableHeadCell>ID</TableHeadCell>
		<TableHeadCell>Modelo</TableHeadCell>
		<TableHeadCell>Câmara</TableHeadCell>
		<TableHeadCell>Dispositivo</TableHeadCell>
		<TableHeadCell>Status</TableHeadCell>
		<TableHeadCell>Ações</TableHeadCell>
	</TableHead>
	<TableBody>
		{#each filteredItems as sensor}
			<TableBodyRow>
				<TableBodyCell class="p-4!"><Checkbox /></TableBodyCell>
				<TableBodyCell>{sensor.id}</TableBodyCell>
				<TableBodyCell>{sensor.modelo}</TableBodyCell>
				<TableBodyCell>
					<a
						href={`/infraestrutura/camaras/${sensor.camara_id}`}
						class="flex items-center gap-2 font-medium hover:underline dark:text-white"
					>
						{sensor.camara}
						<ChevronRightOutline class="h-4 w-4 text-gray-400" />
					</a>
				</TableBodyCell>
				<TableBodyCell>{sensor.dispositivo || '-'}</TableBodyCell>
				<TableBodyCell>
					<Badge border large color={sensor.status === 'Online' ? 'green' : 'red'}>
						{sensor.status}
					</Badge>
				</TableBodyCell>
				<TableBodyCell class="flex gap-2">
					<RowActionsMenu
						menuId={`sensor-actions-button-${sensor.id}`}
						headerLabel="Ações do sensor"
						onEdit={() => onEditSensor(sensor.id)}
						onDelete={() => onDeleteSensor(sensor.id)}
					/>
				</TableBodyCell>
			</TableBodyRow>
		{:else}
			<TableBodyRow>
				<TableBodyCell colspan={7} class="text-center py-4 text-gray-500">
					Nenhum sensor encontrado para "{searchTerm}".
				</TableBodyCell>
			</TableBodyRow>
		{/each}
	</TableBody>
</TableSearch>
